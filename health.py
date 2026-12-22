"""Tunnel-bound internet probes and rolling availability of observed checks."""
import hashlib
import sqlite3
import socket
import ssl
import time
from contextlib import closing
from threading import Thread

from vpn_exit import tunnel_socket

TARGETS = (("1.1.1.1", "cloudflare-dns.com"), ("8.8.8.8", "dns.google"))
INTERVAL = 20
LIMIT = 3


def probe(dev, mtu):
    # Pin the socket before connecting. Verify TLS without using host DNS or a proxy.
    for ip, name in TARGETS:
        try:
            with tunnel_socket(socket.SOCK_STREAM, 2.5, dev) as sock:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_MAXSEG, min(1280, mtu - 40))
                start = time.monotonic()
                sock.connect((ip, 443))
                ms = max(1, round(1000 * (time.monotonic() - start)))
                with ssl.create_default_context().wrap_socket(sock, server_hostname=name):
                    return ms, name
        except (OSError, ValueError):
            continue
    return None, None


class Health:
    def __init__(self):
        self.job = None
        self.due = self.checked = self.misses = 0
        self.ms = self.target = None
        self.outage = False
        self.successes = 0
        self.attempts = self.retry = 0
        self.enabled = True

    def lost(self):
        self.job = None
        self.ms = self.target = None
        self.outage = True
        self.successes = 0

    def backoff(self, now):
        self.lost()
        self.due = 0
        self.attempts += 1
        self.retry = now + min(300, 30 * 2 ** min(4, self.attempts - 1))

    def record(self, now, ms, target):
        self.checked = now
        self.ms, self.target = ms, target
        if ms is None:
            self.successes = 0
            self.misses += 1
            if self.misses >= LIMIT:
                self.lost()
        else:
            self.misses = 0
            self.successes += 1
            if not self.outage or self.successes >= 2:
                self.outage = False
                self.retry = self.attempts = 0

    def tick(self, dev, mtu, now, connected):
        if not self.enabled:
            return
        if not connected:
            self.job = None
            if now >= self.due:
                self.record(now, None, None)
                self.due = now + INTERVAL
            return
        if self.job is not None:
            if not self.job and now < self.due:
                return
            result = self.job[0] if self.job else (None, None)
            self.job = None
            self.record(now, *result)
            if self.outage and self.successes:
                self.due = now + 4
        if now >= self.due:
            # Late workers can only append to their discarded result list.
            result = self.job = []
            self.due = now + INTERVAL
            Thread(target=lambda: result.append(probe(dev, mtu)), daemon=True).start()

    def public(self, status):
        state = status
        if status == "Connected":
            state = ("Handshake only" if not self.enabled else "Degraded" if self.misses
                     else "Checking" if self.ms is None else "Healthy")
        return dict(state=state, enabled=self.enabled, checked=self.checked,
                    ms=self.ms if status == "Connected" else None, target=self.target,
                    failures=self.misses, attempts=self.attempts, retry=self.retry)


class Availability:
    def __init__(self, folder):
        self.path = folder / "health.sqlite"
        self.cached = {}

    def update(self, reports, entries, now):
        for slot, r in reports.items():
            h, p = r["health"], entries[slot]["profile"]
            if not p or not h["enabled"]:
                continue
            identity = hashlib.sha256(str((slot, p["peer"], p["address"], p["endpoint"])).encode()).hexdigest()
            previous, summary, refreshed = self.cached.get(identity, (0, {}, 0))
            stamp = h["checked"]
            if stamp > previous or now - refreshed >= 60:
                with closing(sqlite3.connect(self.path, timeout=.25)) as db, db:
                    db.execute("CREATE TABLE IF NOT EXISTS checks (id TEXT, stamp INTEGER, ok INTEGER, PRIMARY KEY(id,stamp))")
                    if stamp > previous:
                        db.execute("INSERT OR IGNORE INTO checks VALUES(?,?,?)",
                                   (identity, stamp, int(not h["failures"])))
                    if now - refreshed >= 60:
                        db.execute("DELETE FROM checks WHERE stamp <= ?", (now - 86400,))
                    n, ok = db.execute("SELECT count(*),sum(ok) FROM checks WHERE id=? AND stamp>? AND stamp<=?",
                                       (identity, now - 86400, now)).fetchone()
                summary = dict(samples=n, reliability=round(100 * ok / n, 2) if n else None)
                self.cached[identity] = max(previous, stamp), summary, now
            h.update(summary)
