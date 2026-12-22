"""Observe forwarded DNAT traffic after the gateway's filter, inside its namespace."""
import json
import re
import time

import network as net


def rules(slots):
    # Only validated slot numbers enter nft syntax. No credentials, app names or peer addresses.
    lines = ["add table inet wl_ports", "delete table inet wl_ports"]
    if not slots:
        return "\n".join(lines) + "\n"
    lines.append("table inet wl_ports {")
    counters = []
    for slot, wildcard in sorted(slots.items()):
        if not re.fullmatch(r"[0-9]{1,2}", slot):
            raise ValueError("Invalid slot")
        # Explicit mappings have at most 256 keys. Bound discovery in all-ports mode.
        options = "flags dynamic,timeout; timeout 24h; size 4096;" if wildcard else "flags dynamic; size 256;"
        for proto in ("tcp", "udp"):
            for direction in ("rx", "tx", "open") if proto == "tcp" else ("rx", "tx"):
                name = f"p{slot}_{proto}_{direction}"
                lines.append(f" set {name} {{ type inet_service; {options} counter; }}")
                via = (f'iifname "wlv*" oifname "wlwg{slot}" ct direction reply'
                       if direction == "tx" else f'iifname "wlwg{slot}" oifname "wlv*" ct direction original')
                match = f"  {via} ct status dnat meta l4proto {proto} "
                update = f"update @{name} {{ ct original proto-dst counter }}"
                if direction == "open":
                    # Tag the confirmed flow once, never count a bare SYN or a reset as a connection.
                    # This conntrack bit belongs to the private gateway, not the app's namespace.
                    match += "ct status assured tcp flags & (ack | syn | rst) == ack ct mark & 0x80000000 == 0 "
                    update += " ct mark set ct mark | 0x80000000"
                counters.append(match + update)
    lines.extend([" chain observe {", "  type filter hook forward priority 1; policy accept;",
                  *counters, " }", "}"])
    return "\n".join(lines) + "\n"


def decode(raw, slots):
    result, seen, full = {}, set(), set()
    for item in json.loads(raw)["nftables"]:
        row = item.get("set")
        if not row:
            continue
        slot, proto, direction = row["name"][1:].split("_")
        seen.add(row["name"])
        entries = row.get("elem", [])
        if len(entries) >= 4096:
            full.add(slot)
        for element in entries:
            entry = element["elem"]
            port = int(entry["val"])
            count = entry["counter"]
            value = result.setdefault((slot, proto, port), {})
            value[direction] = int(count["packets"])
            value[direction + "Bytes"] = int(count["bytes"])
    if seen != {f"p{s}_{label}" for s in slots for label in ("tcp_rx","tcp_tx","tcp_open","udp_rx","udp_tx")}:
        raise ValueError("Missing counters")
    return result, full


class PortMeter:
    def __init__(self):
        self.signature = ()
        self.previous = {}
        self.started = 0
        self.retry = 0

    def observe(self, reports, apps, forwards):
        # Observability errors must never change forwarding or stop the controller.
        now = int(time.time())
        try:
            self._observe(reports, apps, forwards, now)
        except (net.Failure, ValueError, TypeError, KeyError, AttributeError, IndexError):
            self.signature = None
            self.retry = now + 30
            for report in reports.values():
                if report.get("mappings"):
                    report["meter"] = {"error": True}

    def _observe(self, reports, apps, forwards, now):
        by_id = {a["id"]: a for a in apps if a.get("id")}
        slots = {s: r["mappings"][0]["proto"] == "all" for s,r in reports.items()
                 if r.get("mappings") and any(by_id.get(m["id"], {}).get("accepting") for m in r["mappings"])}
        signature = tuple(sorted(forwards))
        if self.retry > now:
            for r in reports.values():
                if r.get("mappings"):
                    r["meter"] = {"error": True}
            return
        if self.signature != signature:
            net.run(["nft", "-f", "-"], rules(slots))
            self.signature = signature
            self.previous = {}
            self.started = now
        values, full = decode(net.run(["nft", "-j", "list", "table", "inet", "wl_ports"]), slots) if slots else ({}, set())
        fresh = {}
        for slot, report in reports.items():
            if not report.get("mappings"):
                continue
            rows = []
            for rule in report["mappings"]:
                app = by_id.get(rule["id"], {})
                active = bool(app.get("accepting"))
                listeners = app.get("_listeners")
                wildcard = rule["proto"] == "all"
                if wildcard:
                    ports = {(p, n) for s,p,n in values if s == slot}
                    if listeners:
                        ports.update((p, n) for p in listeners for n in listeners[p])
                else:
                    ports = {(rule["proto"], rule["port"])}
                for proto, port in sorted(ports):
                    target = port if wildcard else rule["target"]
                    key = slot, proto, port
                    data = values.get(key, {}) if active else {}
                    prev = self.previous.get(key, {})
                    row = dict(name=rule["name"], proto=proto, port=port, target=target,
                               rx=data.get("rx", 0), tx=data.get("tx", 0),
                               rxBytes=data.get("rxBytes", 0), txBytes=data.get("txBytes", 0),
                               opened=data.get("open", 0))
                    for field, count in (("lastTraffic","rx"), ("lastConnection","opened")):
                        row[field] = (now if row[count] != prev.get(count) else prev.get(field)) if row[count] else None
                    if not app or app.get("state") != "running":
                        status = "stopped"
                    elif not active:
                        status = "paused"
                    elif listeners is None:
                        status = "unknown"
                    elif target not in listeners[proto]:
                        status = "closed"
                    elif not row["lastTraffic"]:
                        status = "waiting"
                    else:
                        status = "receiving" if now-row["lastTraffic"] <= 15 else "idle"
                    row["status"] = status
                    if active:
                        fresh[key] = row
                    rows.append(row)
            rows.sort(key=lambda r: (-(r["lastTraffic"] or 0), r["port"], r["proto"]))
            report["meter"] = dict(rows=rows[:256], total=len(rows), full=slot in full,
                                   since=self.started if slot in slots else None, sampled=now)
        self.previous = fresh

