"""Opt-in IPv4 LAN ports, independent of tunnel and Docker publications."""
import ipaddress
import json
import socket
import subprocess
import sys
from pathlib import Path

import network as net

PRIVATE = tuple(map(ipaddress.IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


def discover():
    rows = json.loads(net.run(net.ns("default") + ["ip", "-j", "-4", "addr", "show", "up"]))
    result = []
    for row in rows:
        dev = row["ifname"]
        if dev.startswith(("lo", "docker", "veth", "br-", "virbr", "wg", "tun", "tailscale", "wlwg")):
            continue
        for addr in row["addr_info"]:
            if addr.get("scope") != "global":
                continue
            ip = addr["local"]
            network = ipaddress.IPv4Network((ip, addr["prefixlen"]), strict=False)
            if any(network.subnet_of(n) for n in PRIVATE):
                result.append(dict(host=ip, network=str(network), dev=dev))
    return result


def published():
    return [dict(host=p.get("IP") or "0.0.0.0", proto=p["Type"], port=p["PublicPort"],
                 target=p["PrivatePort"], name=c["Names"][0].lstrip("/"))
            for c in net.docker("/containers/json") for p in c.get("Ports", [])
            if p.get("PublicPort") and ":" not in p.get("IP", "")]


def binding(r):
    return r["host"], r["proto"], r["port"]


def validate(data, app, hosts, others, external):
    if not isinstance(data, list) or len(data) > 16 or len(data) + len(others) > 48:
        raise ValueError("Use up to 16 local ports per service and 48 in total.")
    result = []
    for r in data:
        if (not isinstance(r, dict) or r.get("proto") not in ("tcp", "udp")
                or type(r.get("enabled")) is not bool
                or any(type(r.get(k)) is not int or not 1 <= r[k] <= 65535 for k in ("port", "target"))):
            raise ValueError("Choose TCP or UDP and ports from 1 to 65535.")
        host = next((h for h in hosts if h["host"] == r.get("host")), None)
        if not host:
            raise ValueError("Select a detected private LAN address.")
        sources = r.get("sources")
        if not isinstance(sources, list) or not 1 <= len(sources) <= 16:
            raise ValueError("Enter 1–16 trusted private IPv4 addresses or networks.")
        allowed = []
        for s in sources:
            try:
                if not isinstance(s, str):
                    raise ValueError
                n = ipaddress.IPv4Network(s)
                if not any(n.subnet_of(block) for block in PRIVATE):
                    raise ValueError
            except ValueError:
                raise ValueError("Use private IPv4 addresses or exact network ranges, such as 192.168.1.0/24.") from None
            allowed.append(str(n))
        for other in others + result + external:
            if (other["host"] in (r["host"], "0.0.0.0") and
                    binding(r)[1:] == binding(other)[1:] and r["enabled"] and other.get("enabled", True)):
                raise ValueError(f'LAN {r["proto"].upper()} {r["port"]} already belongs to {other["name"]}.')
        result.append(dict(id=app["id"], name=app["name"], host=host["host"], dev=host["dev"],
                           proto=r["proto"], port=r["port"], target=r["target"],
                           sources=sorted(set(allowed)), enabled=r["enabled"]))
    return result


def endpoint(app, rule, hosts):
    if not any(h["host"] == rule["host"] and h["dev"] == rule["dev"] for h in hosts):
        raise ValueError("LAN address unavailable")
    if not app or app.get("reason") or app.get("state") != "running" or app.get("mode") == "none":
        raise ValueError("Needs a running app with its own Docker bridge")
    if rule["target"] not in ((app.get("stats") or {}).get("listening") or {}).get(rule["proto"], []):
        raise ValueError("App port is not listening")
    key = net.namespace(app)
    info = net.docker("/containers/" + app["id"] + "/json")["NetworkSettings"]
    if info["SandboxKey"].split("/")[-1] != key:
        raise ValueError("App restarted. Try again.")
    for item in info["Networks"].values():
        if item.get("IPAddress"):
            return key, str(ipaddress.IPv4Address(item["IPAddress"]))
    raise ValueError("No IPv4 bridge address")


class Worker:
    def __init__(self, rule, target):
        self.rule, self.target, self.metrics = rule, target, {}
        self.channel, other = socket.socketpair(type=socket.SOCK_SEQPACKET)
        with other:
            self.proc = subprocess.Popen(
                [sys.executable, str(Path(__file__).with_name("local_worker.py")), str(other.fileno()),
                 json.dumps([rule, *target, rule["dev"]])], pass_fds=(other.fileno(),))
        self.channel.settimeout(2)
        try:
            if self.channel.recv(64) != b"ready":
                raise OSError
            self.channel.setblocking(False)
        except OSError:
            self.close()
            raise ValueError(f'Cannot bind {rule["host"]}:{rule["port"]}. Check for a host port conflict.') from None

    def read(self):
        while True:
            try:
                data = self.channel.recv(2048)
            except BlockingIOError:
                break
            if not data:
                break
            self.metrics = json.loads(data)
        return self.metrics

    def close(self):
        self.channel.close()
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait()


class Access:
    def __init__(self, folder, save):
        self.file, self.save = folder / "lan.json", save
        self.workers = {}
        self.retained = set()
        self.rules = json.loads(self.file.read_text()) if self.file.exists() else []

    def replace_rules(self, rules):
        if rules != self.rules:
            self.save(self.file, rules)
            self.rules = rules

    def stop(self, key):
        if key in self.workers:
            self.workers.pop(key).close()

    def close(self):
        for key in list(self.workers):
            self.stop(key)

    def update(self, data, apps):
        app = next((a for a in apps if a["id"] and a["id"] == data.get("id") and a["name"] == data.get("name")), None)
        if not app or app.get("recoveryConflict"):
            raise ValueError("App changed. Reopen Network access.")
        other = [r for r in self.rules if r["id"] != app["id"]]
        prepared = {}
        try:
            new = data.get("rules")
            hosts = discover() if new else []
            rules = validate(new, app, hosts, other, published() if new else [])
            desired = {binding(r): (r, endpoint(app, r, hosts)) for r in rules if r["enabled"]}
            for key, (r, target) in desired.items():
                old = self.workers.get(key)
                if old and old.rule == r and old.target == target and old.proc.poll() is None:
                    continue
                self.stop(key)
                prepared[key] = Worker(r, target)
            self.save(self.file, other + rules)
        except (OSError, ValueError, net.Failure) as e:
            for w in prepared.values():
                w.close()
            self.scan(apps)
            raise ValueError(str(e) if isinstance(e, ValueError) else "LAN settings unavailable. Check Docker and storage.") from None
        self.rules = other + rules
        for key, w in list(self.workers.items()):
            if w.rule["id"] == app["id"] and key not in desired:
                self.stop(key)
        self.workers.update(prepared)
        for w in prepared.values():
            w.channel.send(b"+")

    def scan(self, apps):
        report = dict(hosts=[], published=[], rules=[], issue="")
        try:
            report["hosts"] = discover()
            report["published"] = published()
        except (net.Failure, ValueError, OSError):
            self.close()
            report["issue"] = "LAN discovery unavailable. Check Docker’s default network namespace."
        by_id = {a["id"]: a for a in apps if a.get("id")}
        self.replace_rules([r for r in self.rules if r["id"] in by_id or r["name"] in self.retained])
        keep = [r for r in self.rules if r["id"] in by_id and by_id[r["id"]]["name"] == r["name"]
                and not by_id[r["id"]].get("recoveryConflict")]
        active = set()
        for r in keep:
            status, metrics = "Off", {}
            if r["enabled"]:
                key = binding(r)
                try:
                    if report["issue"]:
                        raise ValueError("Discovery unavailable")
                    if any(p["host"] in (r["host"], "0.0.0.0") and binding(p)[1:] == key[1:]
                           for p in report["published"]):
                        raise ValueError("Docker port conflict")
                    target = endpoint(by_id[r["id"]], r, report["hosts"])
                    w = self.workers.get(key)
                    if not w or w.target != target or w.rule != r or w.proc.poll() is not None:
                        self.stop(key)
                        w = self.workers[key] = Worker(r, target)
                        w.channel.send(b"+")
                    metrics = w.read()
                    active.add(key)
                    status = "Listening"
                except (OSError, ValueError, net.Failure) as e:
                    status = str(e) if isinstance(e, ValueError) else "Unavailable"
            report["rules"].append(dict(r, status=status, metrics=metrics))
        for key in set(self.workers) - active:
            self.stop(key)
        return report
