"""Runtime for each independently configured WireGuard interface."""
import threading
import time

from health import Health
import network as net
import profile_wg as wg
from vpn_exit import ExitMonitor


class Tunnel:
    def __init__(self, slot):
        self.dev = "wlwg" + slot
        self.monitor = ExitMonitor(self.dev)
        self.health = Health()
        self.active = self.peer = None
        self.since = self.last_probe = self.handshake = 0
        self.start = None

    def clear(self):
        self.monitor.reset()
        self.peer = self.active = self.start = None
        self.since = self.last_probe = self.handshake = 0

    def restart(self, monitor=True):
        self.clear()
        self.health = Health()
        self.health.enabled = monitor

    def check(self, profile, enabled, now):
        h = self.health
        if not enabled:
            self.restart(h.enabled)
            net.down(self.dev)
            return "Paused" if profile else "No profile"
        if self.active is None and now < h.retry:
            h.tick(self.dev, profile["mtu"], now, False)
            return "Reconnecting"
        status = self.link(profile, now)
        if status == "Connecting":
            return "Reconnecting" if h.outage else status
        if status == "Stale":
            h.lost()
        h.tick(self.dev, profile["mtu"], now, status == "Connected")
        if h.outage and not h.enabled and status == "Connected":
            h.outage = False
            h.attempts = h.retry = 0
        if h.outage:
            if not h.successes and now >= h.retry:
                h.backoff(now)
                # Reapply keys and resolve the endpoint again on this interface only.
                self.clear()
                net.up(profile, self.dev)
                self.active = profile
                self.start = now
            return "Reconnecting"
        return status

    def link(self, profile, now):
        if self.active != profile:
            self.clear()
            net.up(profile, self.dev)
            self.active = profile
            self.start = now
        if now - self.last_probe >= 25:
            self.last_probe = now
            threading.Thread(target=net.stimulate, args=(profile["dns"], self.dev), daemon=True).start()
        self.handshake = net.handshake(profile["peer"], self.dev)
        route = net.run(["ip", "-4", "route", "show", "table", net.table(self.dev), "default"])
        if not route or ("dev " + self.dev + " ") not in route + " ":
            raise net.Failure("WireGuard default route missing")
        if self.handshake and self.handshake > now:
            # WireGuard can complete a handshake after this scan began.
            now = int(time.time())
        if self.handshake and 0 <= now - self.handshake < 190:
            self.since = self.since or self.handshake
            return "Connected"
        self.since = 0
        return "Stale" if self.handshake or now - self.start >= 30 else "Connecting"

    def report(self, slot, profile, enabled, status, issue=""):
        current = None
        if status == "Connected":
            try:
                current = net.peer_endpoint(profile["peer"], self.dev)
            except net.Failure:
                pass
        if self.peer != current:
            self.monitor.reset()
            self.peer = current
        info = self.monitor.sample(profile) if current and current != "(none)" else None
        return dict(id=slot, profile=wg.public(profile), on=enabled, status=status,
                    since=self.since, handshake=self.handshake, exit=info, issue=issue, health=self.health.public(status))


def choose(primary, backup, reports, failed=False):
    status = reports[primary]["status"]
    if backup and (status in ("Stale", "Error", "Reconnecting") or (failed and status == "Connecting")) and reports[backup]["status"] == "Connected":
        return backup
    return primary
