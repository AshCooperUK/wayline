"""On-demand reverse DNS for public peers already in an authenticated snapshot."""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
import ipaddress
import json
import re
import socket
import threading
import time

import dns.message
import dns.query
import dns.rdatatype
import dns.resolver
import dns.reversename

from vpn_exit import tunnel_socket

BATCH = 12
TIMEOUT = 1.3


def route_for(app, tunnels):
    if app.get("route") == "Direct" and not app.get("selected"):
        return ("direct", None, None)
    if app.get("route") != "VPN":
        return None
    slot = app.get("active")
    tunnel = tunnels.get(slot)
    if not tunnel or tunnel.get("status") != "Connected":
        return None
    resolver = (tunnel.get("profile") or {}).get("dns")
    if resolver and re.fullmatch(r"[0-9]{1,5}", slot):
        return (slot, "wlwg" + slot, resolver)


def records_for(name, kind, route):
    _, device, resolver = route
    if device:
        # Never fall back to host DNS if a VPN lookup fails.
        query = dns.message.make_query(name, kind)
        with tunnel_socket(socket.SOCK_DGRAM, TIMEOUT, device) as sock:
            reply = dns.query.udp(query, str(ipaddress.IPv4Address(resolver)),
                                  timeout=TIMEOUT, sock=sock)
        return reply.resolve_chaining().answer
    return dns.resolver.Resolver().resolve(name, kind, lifetime=TIMEOUT).rrset


def reverse(address, route):
    records = records_for(dns.reversename.from_address(address), "PTR", route)
    if records and records.rdtype == dns.rdatatype.PTR:
        for record in records:
            host = record.target.to_text(omit_final_dot=True).lower()
            if len(host) <= 253 and all(re.fullmatch(r"[a-z0-9_][a-z0-9_-]{0,62}", s)
                                        for s in host.split(".")):
                return host, min(900, max(1, records.ttl))
    return "", 120


def forward(host, route, kind):
    records = records_for(host + ".", kind, route)
    if not records:
        return set(), 60
    return {r.address for r in records}, min(300, max(1, records.ttl))


def configured(path):
    """Optional local hints. Never accept hostnames or DNS servers from the browser."""
    hosts = {}
    try:
        if path.stat().st_size > 32768:
            return hosts
        items = json.loads(path.read_text())
        if not isinstance(items, list):
            return hosts
        for row in items[:64]:
            if not isinstance(row, dict):
                continue
            app, port, host = row.get("app"), row.get("port"), row.get("host")
            if (isinstance(app, str) and isinstance(port, int) and 1 <= port <= 65535
                    and isinstance(host, str) and "." in host and len(host) <= 253
                    and all(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,62}", s)
                            for s in host.split("."))):
                hosts.setdefault((app, port), set()).add(host.lower())
    except (OSError, ValueError):
        pass
    return hosts


class PeerNames:
    def __init__(self, path):
        self.hosts = configured(path)
        self.pool = ThreadPoolExecutor(max_workers=4)
        self.lock = threading.Lock()
        self.cache = OrderedDict()
        self.pending = set()

    def _lookup(self, key):
        try:
            value, ttl = reverse(*key) if len(key) == 2 else forward(*key)
        except Exception:
            value, ttl = ("" if len(key) == 2 else set()), 60
        with self.lock:
            self.pending.discard(key)
            self.cache[key] = (time.monotonic() + ttl, value)
            if len(self.cache) > 1024:
                self.cache.popitem(last=False)

    def _cached(self, key):
        expires, value = self.cache.get(key, (0, None))
        if expires > time.monotonic():
            return value
        if key not in self.pending and len(self.pending) < 24:
            self.pending.add(key)
            self.pool.submit(self._lookup, key)
        return None

    def get(self, monitor, state, body):
        peers, via = body.get("peers"), body.get("via")
        if (not isinstance(via, str) or not isinstance(peers, list) or len(peers) > BATCH
                or not all(isinstance(p, str) and len(p) <= 45 for p in peers)):
            raise ValueError("Invalid peer list.")
        # The client never supplies the resolver, interface or an unchecked target.
        with monitor.lock:
            if not monitor.cached or time.monotonic() - monitor.last > 15:
                return {}
            rows = monitor.cached["rows"]
        tunnels = {t["id"]: t for t in state.get("tunnels", [])}
        apps = {a["id"]: a for a in state.get("apps", []) if a.get("id")}
        routes = {key: route_for(a, tunnels) for key, a in apps.items()}
        wanted = set(peers)
        targets = {}
        for row in rows:
            address = row["peer"]
            route = routes.get(row["app"])
            if address not in wanted or not row["public"] or not route or route[0] != via:
                continue
            group = targets.setdefault((address, route), set())
            if not row["listening"]:
                group.add((row["app"], row["remotePort"]))
        result = {}
        with self.lock:
            for (address, route), sockets in targets.items():
                ptr = self._cached((address, route))
                pending = ptr is None
                matches = {}
                for app, port in sockets:
                    for host in self.hosts.get((apps[app]["name"], port), ()):
                        addresses = self._cached((host, route, "AAAA" if ":" in address else "A"))
                        if addresses is None:
                            pending = True
                        elif address in addresses:
                            matches.setdefault(f"{app}:{port}", []).append(host)
                result[address] = None if pending else dict(ptr=ptr, matches=matches)
        return result
