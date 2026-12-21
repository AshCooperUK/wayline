"""Runtime for each independently configured WireGuard interface."""
import threading

import network as net
import profile_wg as wg
from vpn_exit import ExitMonitor


class Tunnel:
    def __init__(self, slot):
        self.dev = "wlwg" + slot
        self.monitor = ExitMonitor(self.dev)
        self.active = self.peer = None
        self.since = self.last_probe = self.handshake = 0
        self.start = None

    def clear(self):
        self.monitor.reset()
        self.peer = self.active = self.start = None
        self.since = self.last_probe = self.handshake = 0

    def check(self, profile, enabled, now):
        if not enabled:
            net.down(self.dev)
            self.clear()
            return "Paused" if profile else "No profile"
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
                    since=self.since, handshake=self.handshake, exit=info, issue=issue)


def choose(primary, backup, reports, failed=False):
    status = reports[primary]["status"]
    if backup and (status in ("Stale", "Error") or (failed and status == "Connecting")) and reports[backup]["status"] == "Connected":
        return backup
    return primary
