import collections
import copy
import json
import os
import threading
import time
import network as net
import profile_wg as wg
from tunnels import Tunnel, choose
from history import History
import sqlite3
import isolation


def save(path, data):
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as out:
        json.dump(data, out)
        out.flush()
        os.fsync(out.fileno())
    tmp.replace(path)


class Controller:
    def __init__(self, folder):
        self.file = folder / "settings.json"
        self.config = json.loads(self.file.read_text()) if self.file.exists() else {
            "profile": None, "on": False, "apps": {}, "cleanup": []}
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.links = {}
        self.previous = {}
        self.events = collections.deque(maxlen=150)
        self.config.setdefault("extra", {})
        self.config.setdefault("bindings", {})
        self.config.setdefault("isolation", {})
        self.config.setdefault("inbound", {})
        self.reconcile = threading.RLock()
        self.forwards = ()
        self.history = History(folder)
        self.tunnels = {"0": Tunnel("0")}
        self.tunnel_revision = 0
        self.last_state = {}
        self.failed = set()
        self.state = dict(apps=[], events=[], profile=None, status="Starting", docker=False,
                          on=False, time=0, issue="", handshake=0, since=0)
        self.log("Controller started")

    def log(self, message):
        self.events.appendleft(dict(time=int(time.time()), message=message))
        print(message, flush=True)

    def startup(self, cfg, data):
        name, enabled = data.get("name"), data.get("enabled")
        app = next((a for a in self.state["apps"] if a["name"] == name), None)
        if (not app or type(enabled) is not bool or app["id"] != data.get("id")
                or app["reason"] or app["mode"] == "none"):
            raise ValueError("Refresh and select a running bridge app.")
        current = cfg["isolation"].get(name)
        if enabled == bool(current):
            return
        if not cfg["apps"].get(name) or app["route"] not in ("VPN", "Blocked"):
            raise ValueError("Enable VPN and Guard for this app first.")
        try:
            if enabled:
                plan = isolation.plan(app)
                cfg["isolation"][name] = plan
                # Journal the original endpoints before the first Docker change.
                save(self.file, cfg)
                self.config = copy.deepcopy(cfg)
                try:
                    isolation.enable(plan)
                except Exception:
                    isolation.restore(plan)
                    del cfg["isolation"][name]
                    save(self.file, cfg)
                    self.config = cfg
                    raise
            else:
                if current["id"] != app["id"]:
                    raise net.Failure("The original container has been replaced.")
                key = net.namespace(app)
                link = self.links.get(key) or net.Link(key)
                if not link.owned():
                    raise net.Failure("Guard must be active while restoring Docker networking.")
                # Give Docker its main-table default route back. Keep the deny policy installed.
                link.clear_link()
                isolation.restore(current)
                del cfg["isolation"][name]
            save(self.file, cfg)
            self.config = cfg
            self.tunnel_revision += 1
            self.state = {**self.state, "apps": [
                {**row, "managed": enabled, "strict": enabled, "lan": enabled and bool(plan["ports"])}
                if row["name"] == name else row for row in self.state["apps"]]}
            self.log(name + (" · strict startup enabled" if enabled else " · Docker networks restored"))
        except net.Failure as exc:
            raise ValueError(str(exc)) from None
        finally:
            self.wake.set()

    def clear_inbound(self):
        if self.forwards:
            net.forwarding([])
            self.forwards = ()

    def change(self, op, data):
        with self.reconcile, self.lock:
            cfg = copy.deepcopy(self.config)
            slot = data.get("slot", "0")
            if not isinstance(slot, str) or slot not in ["0", "new", *cfg["extra"]]:
                raise ValueError("Choose an existing profile.")
            if slot == "new":
                if op != "profile":
                    raise ValueError("Select an existing profile.")
                if not cfg["profile"]:
                    slot = "0"
                else:
                    slot = next((str(i) for i in range(1, 16) if str(i) not in cfg["extra"]), None)
                    if not slot:
                        raise ValueError("Up to 16 profiles are supported.")
                    cfg["extra"][slot] = {}
            target = cfg if slot == "0" else cfg["extra"][slot]
            if op == "startup":
                try:
                    return self.startup(cfg, data)
                except (OSError, KeyError, TypeError):
                    raise ValueError("Docker network update incomplete. Check the app and refresh.") from None
            if op == "profile":
                profile = wg.parse(data.get("config"), data.get("name"))
                for other, entry in {"0": cfg, **cfg["extra"]}.items():
                    if other != slot:
                        other_profile = entry["profile"]
                        if other_profile["name"].casefold() == profile["name"].casefold():
                            raise ValueError("Choose a unique profile name.")
                        if (profile["peer"], profile["private"]) == (other_profile["peer"], other_profile["private"]):
                            raise ValueError("This WireGuard peer and client key are already configured.")
                cfg["inbound"].pop(slot, None)
                target.update(profile=profile, on=True)
                message = "WireGuard configuration saved · " + profile["name"]
            elif op == "remove":
                if slot == "0" or any(slot in pair for pair in cfg["bindings"].values()):
                    raise ValueError("Reassign linked apps first. The default profile can be replaced.")
                del cfg["extra"][slot]
                message = "Removed profile · " + target["profile"]["name"]
            elif op == "power":
                if not target["profile"] or type(data.get("on")) is not bool:
                    raise ValueError("Import a WireGuard configuration first.")
                target["on"] = data["on"]
                message = target["profile"]["name"] + (" · requested" if target["on"] else " · paused")
            elif op == "routes":
                names = data.get("names")
                enabled, guard = data.get("enabled"), data.get("guard")
                if not isinstance(names, list) or not names or type(enabled) is not bool or type(guard) is not bool:
                    raise ValueError("Select at least one application.")
                items = {a["name"]: a for a in self.state["apps"]}
                if enabled and not cfg["profile"]:
                    raise ValueError("Import a WireGuard configuration first.")
                backup = data.get("backup", "")
                if not isinstance(backup, str) or (backup and (backup == slot or backup not in ["0", *cfg["extra"]])):
                    raise ValueError("Choose a different backup profile.")
                for name in names:
                    if not isinstance(name, str) or name not in items or (enabled and items[name]["reason"]):
                        raise ValueError("Refresh the list and select supported running apps.")
                    if enabled:
                        if (name in cfg["isolation"] or items[name].get("strict")) and not guard:
                            raise ValueError("Strict startup requires VPN Guard.")
                        if "slot" in data or name not in cfg["bindings"]:
                            cfg["bindings"][name] = [slot, backup]
                        if cfg["bindings"][name][1] and not guard:
                            raise ValueError("Keep Guard enabled during failover or remove the backup first.")
                        if "twoWay" in data and (type(data["twoWay"]) is not bool or len(names) != 1):
                            raise ValueError("Choose one app at a time for inbound access.")
                        primary = cfg["bindings"][name][0]
                        for old, owner in list(cfg["inbound"].items()):
                            if owner["name"] == name and (primary != old or not guard or data.get("twoWay") is False):
                                del cfg["inbound"][old]
                        if data.get("twoWay") is True:
                            if not guard or data.get("id") != items[name]["id"]:
                                raise ValueError("Enable Guard and confirm the current container.")
                            owner = cfg["inbound"].get(primary)
                            if owner and owner["name"] != name:
                                raise ValueError("All ports are already assigned to " + owner["name"] + ". Disable its two-way VPN first.")
                            cfg["inbound"][primary] = {"name": name, "id": items[name]["id"]}
                        cfg["apps"][name] = guard
                        if name in cfg["cleanup"]:
                            cfg["cleanup"].remove(name)
                    elif name in cfg["apps"]:
                        if name in cfg["isolation"]:
                            raise ValueError("Turn off strict startup to restore the original Docker networks first.")
                        cfg["inbound"] = {k:v for k,v in cfg["inbound"].items() if v["name"] != name}
                        del cfg["apps"][name]
                        cfg["bindings"].pop(name, None)
                        cfg["cleanup"].append(name)
                message = ("VPN + Guard" if guard else "VPN with direct fallback") if enabled else "Direct"
                if data.get("twoWay"):
                    message += " + inbound TCP/UDP"
                message += " requested for " + ", ".join(names)
            else:
                raise ValueError("Unsupported operation.")
            if self.forwards and (cfg["inbound"] != self.config["inbound"] or op != "routes"):
                self.clear_inbound()
            save(self.file, cfg)
            self.config = cfg
            self.tunnel_revision += 1
            if op != "routes":
                if slot in self.tunnels:
                    self.tunnels[slot].monitor.reset()
                panels = [r for r in self.state.get("tunnels", []) if r["id"] != slot]
                new = {}
                if op != "remove":
                    new = dict(id=slot, exit=None, profile=wg.public(target["profile"]), on=target["on"],
                               status="Connecting" if target["on"] else "Paused", since=0, handshake=0, issue="")
                    panels.append(new)
                self.state = {**self.state, **(new if slot == "0" else {}), "tunnels": panels}
            self.log(message)
            self.wake.set()

    def tunnel(self, cfg, now):
        return self.tunnels["0"].check(cfg["profile"], cfg["on"], now)

    def sample(self, a, now, key):
        stats = net.stats(key)
        last_t, last = self.previous.get(key, (now, stats))
        for k, rate in [("rx", "down"), ("tx", "up")]:
            stats[rate] = max(0, round((stats[k] - last[k]) / max(.1, now - last_t)))
        self.previous[key] = now, stats
        a["stats"] = stats
        a["sandbox"] = key

    def poll(self):
        with self.reconcile:
            try:
                self.scan()
            except Exception:
                self.clear_inbound()
                raise

    def scan(self):
        with self.lock:
            cfg = copy.deepcopy(self.config)
            revision = self.tunnel_revision
        now = int(time.time())
        entries = {"0": cfg, **cfg["extra"]}
        reports = {}
        issues = []
        for slot in set(self.tunnels) - set(entries):
            net.down(self.tunnels.pop(slot).dev)
        for slot, entry in entries.items():
            if slot not in self.tunnels:
                self.tunnels[slot] = Tunnel(slot)
            runtime = self.tunnels[slot]
            problem = ""
            try:
                status = (self.tunnel(cfg, now) if slot == "0" else
                          runtime.check(entry["profile"], entry["on"], now))
            except net.Failure as exc:
                net.down(runtime.dev)
                runtime.clear()
                status, problem = "Error", str(exc)
                issues.append(entry["profile"]["name"] + " · " + problem)
            with self.lock:
                if revision != self.tunnel_revision:
                    return
                reports[slot] = runtime.report(slot, entry["profile"], entry["on"], status, problem)
            if status in ("Stale", "Error"):
                self.failed.add(slot)
            elif status != "Connecting":
                self.failed.discard(slot)
            prev = next((t for t in self.state.get("tunnels", []) if t["id"] == slot), {})
            if prev.get("status") != status:
                self.log((entry["profile"] or {}).get("name", "Tunnel") + " · " + status)
        public = dict(reports["0"], tunnels=[r for r in reports.values() if r["profile"]], time=now)
        try:
            items = net.inventory()
        except net.Failure as e:
            self.clear_inbound()
            with self.lock:
                if revision == self.tunnel_revision:
                    self.state = {**self.state, **public, "docker": False, "issue": str(e)}
            return
        known = {a["name"] for a in items}
        ids = {a["id"] for a in items}
        changed = False
        for name, plan in list(cfg["isolation"].items()):
            if plan["id"] not in ids:
                try:
                    if isolation.retire(plan):
                        del cfg["isolation"][name]
                        self.log(name + " · container removed. Re-enable strict startup on the replacement.")
                        changed = True
                except net.Failure:
                    issues.append("Could not retire LAN relay for " + name)
        for primary, owner in list(cfg["inbound"].items()):
            if owner["id"] not in ids and isolation.request(
                    "GET", "/containers/" + owner["id"] + "/json", missing=True) is None:
                del cfg["inbound"][primary]
                self.log(owner["name"] + " · removed inbound access for deleted container")
                changed = True
        if changed:
            with self.lock:
                save(self.file, cfg)
                self.config = copy.deepcopy(cfg)
        for name in set(cfg["apps"]) - known:
            items.append(dict(name=name, reason="Container missing", state="missing", mode="—",
                              image="Saved rule", networks=[], id=""))
        forwards = []
        live = set()
        done = set()
        for a in items:
            name = a["name"]
            selected, guard = name in cfg["apps"], cfg["apps"].get(name, False)
            plan = cfg["isolation"].get(name)
            isolated = bool(plan and plan["id"] == a["id"] and a["networks"] == [plan["network"]])
            strict = a.get("strict", False) or isolated
            a.update(strict=strict, managed=bool(plan), lan=bool(isolated and plan["ports"]))
            guard = selected and (guard or strict)
            primary, backup = cfg["bindings"].get(name, ["0", ""])
            slot = choose(primary, backup, reports, primary in self.failed)
            inbound = cfg["inbound"].get(primary)
            a.update(twoWay=bool(inbound and inbound["name"] == name and inbound["id"] == a["id"]),
                     accepting=False)
            status = reports[slot]["status"]
            a.update(selected=selected, guard=guard, slot=primary, backup=backup, active=slot,
                     route="Unavailable" if a["reason"] else "Isolated" if strict else "Direct",
                     stats=None, error="")
            if a["reason"]:
                continue
            try:
                key = net.namespace(a)
                live.add(key)
                if selected or name in cfg["cleanup"] or key in self.links:
                    link = self.links.setdefault(key, net.Link(key))
                    if selected and (guard or status == "Connected"):
                        used = {l.index for l in self.links.values() if hasattr(l, "index")}
                        if not hasattr(link, "index"):
                            link.index = next(i for i in range(1, 32768) if i not in used)
                        link.attach(entries[slot]["profile"], link.index, status == "Connected",
                                    self.tunnels[slot].dev, strict)
                        a["route"] = "VPN" if status == "Connected" else "Blocked"
                        if plan and not isolated:
                            a["error"] = "Startup isolation changed. Review this app’s Docker networks."
                        if isolated and plan["ports"]:
                            try:
                                isolation.repair(plan)
                            except net.Failure:
                                a["lan"] = False
                                a["error"] = "LAN relay unavailable. Check for a host port conflict."
                        if a["twoWay"] and primary == slot and a["route"] == "VPN" and guard:
                            forwards.append((self.tunnels[slot].dev, link.dev,
                                             entries[slot]["profile"]["address"], link.client))
                            a["accepting"] = True
                    else:
                        link.detach()
                        del self.links[key]
                        a["route"] = "Fallback" if selected else "Isolated" if strict else "Direct"
                        if name in cfg["cleanup"]:
                            done.add(name)
            except net.Failure as e:
                if selected or name in cfg["cleanup"]:
                    a.update(route="Unverified", error=str(e))
                else:
                    a.update(route="Unavailable", reason=str(e))
                continue
            try:
                self.sample(a, time.monotonic(), key)
            except net.Failure:
                pass
        if forwards or self.forwards:
            net.forwarding(forwards)
            self.forwards = tuple(forwards)
        for key in set(self.links) - live:
            self.links.pop(key).stop_proxy()
        for key in set(self.previous) - live:
            self.previous.pop(key)
        try:
            self.history.record(items, now)
        except (sqlite3.Error, OSError):
            issues.append("History unavailable. Check the data volume.")
        for a in items:
            a.pop("sandbox", None)
            if a.get("stats"):
                a["stats"].pop("devices", None)
            key = a["name"]
            label = a["route"] + (" · " + reports[a["active"]]["profile"]["name"] if a["route"] == "VPN" else "") + (" · " + a["error"] if a["error"] else "")
            if self.last_state.get(key) != label and (a["selected"] or key in self.last_state):
                self.log(key + " · " + label)
            self.last_state[key] = label
        with self.lock:
            if revision != self.tunnel_revision:
                return
            if done and self.config == cfg:
                self.config["cleanup"] = [n for n in cfg["cleanup"] if n not in done]
                save(self.file, self.config)
            self.state = dict(public, apps=items, docker=True, events=list(self.events))
            self.state["issue"] = " · ".join(issues)

    def loop(self):
        while True:
            self.wake.clear()
            try:
                self.poll()
            except Exception as e:
                self.log("Scan failed · " + type(e).__name__)
                self.state = {**self.state, "docker": False, "exit": None, "issue": "Scan failed. Check the container logs."}
            self.wake.wait(3)
