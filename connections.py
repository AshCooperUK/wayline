"""Authenticated, on-demand socket snapshots. No DNS, remote lookups or packet capture."""
import ipaddress
import os
import re
import threading
import time

import network as net

MAX_ROWS = 2000
MAX_APP = 400
LIMIT = 512 * 1024


def endpoint(value):
    address, port = value.rsplit(":", 1)
    ip = ipaddress.ip_address(address.split("%")[0].strip("[]"))
    return getattr(ip, "ipv4_mapped", None) or ip, int(port)


def sockets(output, app):
    listeners = (app.get("stats") or {}).get("listening", {})
    for line in output.splitlines():
        # ss -HnOtiu state established omits the state column for a single state.
        fields = line.split(None, 5)
        if len(fields) < 5 or fields[0] not in ("tcp","udp"):
            continue
        try:
            local, lp = endpoint(fields[3])
            remote, rp = endpoint(fields[4])
        except ValueError:
            continue
        if not rp or remote.is_loopback or remote.is_multicast or remote.is_unspecified:
            continue
        proto = fields[0]
        meta = fields[5] if len(fields) == 6 else ""
        data = dict(re.findall(r"\b(bytes_received|bytes_sent|rtt):([0-9]+(?:\.[0-9]+)?)",meta))
        public = remote.is_global and not remote.is_reserved and not remote.is_link_local
        yield dict(app=app["id"], proto=proto, local=str(local), port=lp,
                   peer=str(remote), remotePort=rp, public=public,
                   listening=lp in listeners.get(proto,[]),
                   rx=int(data.get("bytes_received",0)) if proto=="tcp" else None,
                   tx=int(data.get("bytes_sent",0)) if proto=="tcp" else None,
                   latency=float(data["rtt"]) if "rtt" in data else None)


def sample(app):
    # Bound output per namespace. No process names, payloads or host networking.
    key = net.namespace(app)
    return net.run(net.ns(key) + ["sh","-c",
        f"(ss -HnOtiu state established 2>/dev/null && echo DONE || echo ERROR) | head -c {LIMIT}"])


class Monitor:
    def __init__(self):
        self.db = None
        try:
            import maxminddb
            self.db = maxminddb.open_database(os.environ.get("WAYLINE_GEO_DB","/app/city.mmdb"))
        except Exception:
            pass  # Connections still work when the optional dataset isn't installed.
        self.lock = threading.Lock()
        self.previous = {}
        self.cached = None
        self.last = -100
        self.expiry = None

    def locate(self, address):
        if not self.db:
            return None
        try:
            if not ipaddress.ip_address(address).is_global:
                return None
            entry = self.db.get(address) or {}
            loc = entry["location"]
            lat, lon = float(loc["latitude"]), float(loc["longitude"])
            if -90 <= lat <= 90 and -180 <= lon <= 180:
                country = entry.get("country", {})
                return dict(lat=round(lat,3), lon=round(lon,3),
                            code=country.get("iso_code",""),
                            country=country.get("names",{}).get("en",""),
                            city=entry.get("city",{}).get("names",{}).get("en",""))
        except Exception:
            return None

    def enrich(self, state):
        # Never use a server endpoint or a profile name as evidence of an exit.
        def fill(report):
            if not report:
                return report
            if report.get("previous"):
                return dict(report, previous=fill(report["previous"]))
            if not report.get("ip") or report.get("code"):
                return report
            p = self.locate(report["ip"])
            return dict(report, **{k:p[k] for k in ("code","country","city")}, offlineGeo=True) if p else report
        return dict(state, exit=fill(state.get("exit")),
                    tunnels=[dict(t, exit=fill(t.get("exit"))) for t in state.get("tunnels",[])])

    def expire(self):
        with self.lock:
            if time.monotonic()-self.last >= 15:
                self.cached, self.previous = None, {}

    def read(self, state):
        if not state.get("docker"):
            raise ValueError("Waiting for Docker.")
        with self.lock:
            now = time.monotonic()
            if self.cached and now - self.last < 2:
                return self.cached
            rows, places, totals, missing = [], {}, {}, []
            limited = False
            for a in state["apps"]:
                if a.get("reason") or a.get("state") != "running" or not a.get("id"):
                    continue
                if len(rows) >= MAX_ROWS or time.monotonic()-now > 6:
                    limited = True
                    break
                try:
                    output = sample(a)
                    if output.endswith("ERROR"):
                        missing.append(a["id"])
                        continue
                    if not output.endswith("DONE"):
                        limited = True
                        output = output.rpartition("\n")[0]
                    for i,r in enumerate(sockets(output,a)):
                        if i >= MAX_APP or len(rows) >= MAX_ROWS:
                            limited = True
                            break
                        key = tuple(r[k] for k in ("app","proto","local","port","peer","remotePort"))
                        if r["rx"] is not None:
                            totals[key] = r["rx"],r["tx"]
                            old = self.previous.get(key)
                            dt = now-self.last
                            if old and 0 < dt < 12 and r["rx"] >= old[0] and r["tx"] >= old[1]:
                                r.update(down=round((r["rx"]-old[0])/dt),up=round((r["tx"]-old[1])/dt))
                        if r["public"] and r["peer"] not in places:
                            places[r["peer"]] = self.locate(r["peer"])
                        rows.append(r)
                except (net.Failure, OSError, KeyError, ValueError):
                    missing.append(a["id"])
            for t in state.get("tunnels",[]):
                ip = (t.get("exit") or {}).get("ip")
                if ip and ip not in places:
                    places[ip] = self.locate(ip)
            self.cached = dict(time=int(time.time()), rows=rows, places=places,
                               limited=limited, missing=missing, geo=bool(self.db))
            self.previous, self.last = totals, now
            if self.expiry:
                self.expiry.cancel()
            self.expiry = threading.Timer(16,self.expire)
            self.expiry.daemon = True
            self.expiry.start()
            return self.cached
