import re
import collections
import secrets
import policies
import copy
import json
import os
import threading
import time
import network as net
import profile_wg as wg
from tunnels import Tunnel, choose
from history import History
from health import Health, Availability
import sqlite3
import isolation
import local_access
import app_links
import grouping
import recovery
from notifications import Notifications
from port_meter import PortMeter
import ipaddress
import sys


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
        self.config.setdefault("default", "0")
        self.config.setdefault("ports", {})
        self.instance = secrets.token_hex(10)
        self.reconcile = threading.RLock()
        self.forwards = ()
        self.history = History(folder)
        self.availability = Availability(folder)
        self.notifications = Notifications(folder, save)
        self.port_meter = PortMeter()
        self.local = local_access.Access(folder, save)
        self.recovery = recovery.Recovery(folder, save)
        self.local.retained = set(self.recovery.records)
        self.groups = grouping.Groups(folder, save)
        self.communication = app_links.Links(folder, save)
        self.missing_scans = {}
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
                or app["reason"] or app.get("recoveryConflict") or app["mode"] == "none"):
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

    def restore_strict(self, cfg, app):
        # The replacement already has a blocking Guard. Journal its own
        # networks, never reuse the removed container's Docker endpoints.
        name = app["name"]
        plan = cfg["isolation"].get(name) or isolation.plan(app)
        if plan["id"] != app["id"]:
            raise net.Failure("Waiting for the previous app’s isolation network to retire.")
        cfg["isolation"][name] = plan
        save(self.file, cfg)
        self.config = copy.deepcopy(cfg)
        try:
            isolation.enable(plan)
        except net.Failure:
            isolation.restore(plan)
            del cfg["isolation"][name]
            save(self.file, cfg)
            self.config = copy.deepcopy(cfg)
            raise
        cfg["pendingStrict"].remove(name)
        save(self.file, cfg)
        self.config = copy.deepcopy(cfg)
        self.tunnel_revision += 1
        self.log(name + " · restored strict startup on replacement")
        return plan

    def clear_inbound(self):
        if self.forwards:
            net.forwarding([])
            self.forwards = ()

    def forget(self, cfg, data):
        name = data.get("name")
        if (not self.state.get("docker") or not isinstance(name, str)
                or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", name)
                or name not in cfg["apps"] or name in cfg["isolation"]
                or not any(r["id"] == data.get("id") and r["kind"] == "missing"
                           and r["name"] == name for r in self.notifications.active)):
            raise ValueError("Only a missing application with a saved rule can be forgotten.")
        try:
            # A replacement may have appeared since the confirmation opened.
            if isolation.request("GET", "/containers/" + name + "/json", missing=True) is not None:
                raise ValueError("This container is back. Its VPN assignment was kept.")
        except net.Failure:
            raise ValueError("Docker could not verify removal. The VPN assignment was kept.") from None
        self.remove_assignment(cfg, name)
        self.recovery.forget(name, self.local)
        save(self.file, cfg)
        self.config = cfg
        self.tunnel_revision += 1
        self.state.pop("revision", None)
        self.log(name + " · removed saved VPN assignment for missing container")
        self.wake.set()

    @staticmethod
    def remove_assignment(cfg, name):
        cfg["apps"].pop(name, None)
        if name in cfg.get("pendingStrict", []):
            cfg["pendingStrict"].remove(name)
        cfg["bindings"].pop(name, None)
        cfg["cleanup"] = [n for n in cfg["cleanup"] if n != name]
        for slot in set(cfg["ports"]) | set(cfg["inbound"]):
            policies.forget_ports(cfg, slot, name)

    def prune_missing(self, cfg, known, now):
        # Preserve assignments through normal Compose replacements. Require both a
        # sustained missing incident and fresh observations, including after restart.
        since = {n["name"]: n["since"] for n in self.notifications.active if n["kind"] == "missing"}
        self.missing_scans = {n: self.missing_scans.get(n, 0) + 1 for n in cfg["apps"] if n not in known}
        removed = []
        for name, scans in self.missing_scans.items():
            grace = recovery.WINDOW if name in self.recovery.records else 300
            if (scans < 3 or now - since.get(name, now) < grace or name in cfg["isolation"]
                    or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", name)):
                continue
            try:
                if isolation.request("GET", "/containers/" + name + "/json", missing=True) is not None:
                    self.missing_scans[name] = 0
                    continue
            except net.Failure:
                self.missing_scans[name] = 0
                continue
            self.remove_assignment(cfg, name)
            removed.append(name)
        return removed

    def change(self, op, data):
        with self.reconcile, self.lock:
            if op == "notifications":
                try:
                    self.notifications.acknowledge(data)
                except OSError:
                    raise ValueError("Unable to save notification preferences.") from None
                self.state = {**self.state, "notifications": self.notifications.public()}
                return
            cfg = copy.deepcopy(self.config)
            slot = data.get("slot", cfg["default"])
            if op in ("remove", "ports", "forget", "lan", "groups", "discardOld", "communication"):
                if data.get("revision") != self.instance + "-" + str(self.tunnel_revision):
                    raise ValueError("The configuration changed. Reopen this panel and review the changes.")
            if op == "communication":
                if not self.state.get("docker") or not self.state.get("revision"):
                    raise ValueError("Wait for Docker to refresh.")
                self.communication.update(data)
                self.tunnel_revision += 1
                self.state.pop("revision",None)
                self.log("Local app communication updated for "+str(len(data["changes"]))+" services")
                self.wake.set()
                return
            if op == "groups":
                if not self.state.get("docker"):
                    raise ValueError("Wait for Docker to reconnect.")
                self.groups.update(data, self.state["apps"])
                self.tunnel_revision += 1
                apps = [dict(a) for a in self.state["apps"]]
                self.groups.apply(apps)
                self.state = {**self.state, "apps": apps, "revision": self.instance + "-" + str(self.tunnel_revision)}
                self.wake.set()
                return
            if op == "lan":
                if not self.state.get("docker"):
                    raise ValueError("Wait for Docker to reconnect.")
                self.recovery.remember(self.state["apps"], [data.get("name")])
                self.local.update(data, self.state["apps"])
                self.tunnel_revision += 1
                self.state.pop("revision", None)
                self.log("LAN access updated for " + data["name"])
                self.wake.set()
                return
            if op == "discardOld":
                name = data.get("name")
                app = next((a for a in self.state["apps"] if a["name"] == name
                            and a["id"] == data.get("id") and a.get("recoveryConflict")), None)
                if not app or not self.state.get("docker") or name in cfg["isolation"]:
                    raise ValueError("Refresh and check the replacement first.")
                old = self.recovery.records.get(name)
                if old and not recovery.gone(old["id"]):
                    raise ValueError("Wait until Docker has removed the previous container.")
                try:
                    net.namespace(app)
                except net.Failure:
                    raise ValueError("Refresh and check the replacement’s network.") from None
                protected = name in cfg["apps"]
                self.remove_assignment(cfg, name)
                if protected:
                    cfg["apps"][name] = True
                    cfg["bindings"][name] = [policies.BLOCKED, ""]
                save(self.file, cfg)
                self.config = cfg
                self.recovery.forget(name, self.local)
                self.tunnel_revision += 1
                self.state.pop("revision", None)
                self.log(name + " · discarded previous app settings")
                self.wake.set()
                return
            if op == "forget":
                return self.forget(cfg, data)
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
            if slot != "new" and op != "profile" and slot == "0" and not cfg["profile"] and cfg["extra"]:
                raise ValueError("This profile was removed. Refresh the page.")
            if op in ("preferences", "order"):
                entries = policies.entries(cfg)
                if not target.get("profile"):
                    raise ValueError("Choose an existing profile.")
                if op == "order":
                    order = data.get("order")
                    if not isinstance(order, list) or not all(isinstance(i, str) for i in order) or sorted(order) != sorted(entries):
                        raise ValueError("Refresh to reorder all profiles.")
                    cfg["order"] = order
                else:
                    name, colour, monitor = data.get("name"), data.get("colour"), data.get("monitor")
                    if not isinstance(name, str) or not 0 < len(name.strip()) <= 60:
                        raise ValueError("Use a name of up to 60 characters.")
                    if any(i != slot and e["profile"]["name"].casefold() == name.strip().casefold() for i,e in entries.items()):
                        raise ValueError("Choose a unique profile name.")
                    if not isinstance(colour, str) or not re.fullmatch("#[0-9a-fA-F]{6}", colour) or type(monitor) is not bool:
                        raise ValueError("Check the profile colour and monitoring settings.")
                    target["profile"]["name"] = name.strip()
                    target.update(colour=colour, monitor=monitor)
                save(self.file, cfg)
                self.config = cfg
                self.tunnel_revision += 1
                for row in self.state.get("tunnels", []):
                    if row["id"] == slot and op == "preferences":
                        row["profile"]["name"] = name.strip()
                        row["colour"] = colour
                        row.setdefault("health", {})["enabled"] = monitor
                        if slot == cfg["default"] and self.state["profile"]:
                            self.state["profile"]["name"] = name.strip()
                self.state["order"] = cfg.get("order", [])
                self.state["revision"] = self.instance + "-" + str(self.tunnel_revision)
                self.log("Dashboard order saved" if op == "order" else name.strip() + " · preferences saved")
                self.wake.set()
                return
            if op == "startup":
                try:
                    return self.startup(cfg, data)
                except (OSError, KeyError, TypeError):
                    raise ValueError("Docker network update incomplete. Check the app and refresh.") from None
            if op == "profile":
                profile = wg.parse(data.get("config"), data.get("name"))
                for other, entry in policies.entries(cfg).items():
                    if other != slot:
                        other_profile = entry["profile"]
                        if other_profile["name"].casefold() == profile["name"].casefold():
                            raise ValueError("Choose a unique profile name.")
                        if (profile["peer"], profile["private"]) == (other_profile["peer"], other_profile["private"]):
                            raise ValueError("This WireGuard peer and client key are already configured.")
                policies.forget_ports(cfg, slot)
                target.update(profile=profile, on=True)
                message = "WireGuard configuration saved · " + profile["name"]
            elif op == "ports":
                policies.set_rules(cfg, slot, data.get("rules"), {a["name"]: a for a in self.state["apps"]})
                message = "Inbound settings saved · " + target["profile"]["name"]
            elif op == "remove":
                removed, affected = policies.remove(cfg, slot, data)
                if data.get("action") == "direct":
                    # Restore managed LAN bridges while the old Guard is still installed.
                    for name in affected:
                        plan = cfg["isolation"].get(name)
                        if plan:
                            self.startup(copy.deepcopy(self.config), dict(name=name, id=plan["id"], enabled=False))
                            del cfg["isolation"][name]
                message = "Deleted VPN · " + removed
                if affected:
                    message += " · " + data["action"] + " · " + ", ".join(affected)
            elif op == "reconnect":
                if not target.get("profile") or not target.get("on"):
                    raise ValueError("Connect the tunnel first.")
                message = target["profile"]["name"] + " · reconnect requested"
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
                if enabled and not policies.entries(cfg):
                    raise ValueError("Import a WireGuard configuration first.")
                backup = data.get("backup", "")
                if not isinstance(backup, str) or (backup and (backup == slot or backup not in policies.entries(cfg))):
                    raise ValueError("Choose a different backup profile.")
                for name in names:
                    if not isinstance(name, str) or name not in items or (enabled and items[name]["reason"]):
                        raise ValueError("Refresh the list and select supported running apps.")
                    if enabled:
                        if items[name].get("recoveryConflict"):
                            raise ValueError("Review the replacement in app details first.")
                        if (name in cfg["isolation"] or items[name].get("strict")) and not guard:
                            raise ValueError("Strict startup requires VPN Guard.")
                        if "slot" in data or name not in cfg["bindings"] or cfg["bindings"][name][0] == policies.BLOCKED:
                            if "slot" not in data and cfg["bindings"].get(name, [""])[0] == policies.BLOCKED:
                                raise ValueError("Choose a primary VPN before changing Guard.")
                            cfg["bindings"][name] = [slot, backup]
                        if cfg["bindings"][name][1] and not guard:
                            raise ValueError("Keep Guard enabled during failover or remove the backup first.")
                        if "twoWay" in data and (type(data["twoWay"]) is not bool or len(names) != 1):
                            raise ValueError("Choose one app at a time for inbound access.")
                        primary = cfg["bindings"][name][0]
                        for old in list(cfg["ports"]):
                            if primary != old or not guard:
                                policies.forget_ports(cfg, old, name)
                        for old, owner in list(cfg["inbound"].items()):
                            if owner["name"] == name and (primary != old or not guard or data.get("twoWay") is False):
                                del cfg["inbound"][old]
                        if data.get("twoWay") is True:
                            if not guard or data.get("id") != items[name]["id"]:
                                raise ValueError("Enable Guard and confirm the current container.")
                            if cfg["ports"].get(primary):
                                raise ValueError("Use the VPN Ports panel to review existing mappings first.")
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
                        for old in set(cfg["ports"]) | set(cfg["inbound"]):
                            policies.forget_ports(cfg, old, name)
                        del cfg["apps"][name]
                        cfg["bindings"].pop(name, None)
                        cfg["cleanup"].append(name)
                message = ("VPN + Guard" if guard else "VPN with direct fallback") if enabled else "Direct"
                if data.get("twoWay"):
                    message += " + inbound TCP/UDP"
                message += " requested for " + ", ".join(names)
            else:
                raise ValueError("Unsupported operation.")
            if self.forwards and (cfg["inbound"] != self.config["inbound"] or cfg["ports"] != self.config["ports"] or op != "routes"):
                self.clear_inbound()
            if op == "routes" and enabled:
                self.recovery.remember(self.state["apps"], names)
            save(self.file, cfg)
            self.config = cfg
            self.tunnel_revision += 1
            if op not in ("routes", "ports"):
                if slot in self.tunnels:
                    self.tunnels[slot].restart(target.get("monitor", True))
                self.failed.discard(slot)
                panels = [r for r in self.state.get("tunnels", []) if r["id"] != slot]
                if op != "remove":
                    panels.append(dict(id=slot, exit=None, profile=wg.public(target["profile"]), on=target["on"],
                                       status="Connecting" if target["on"] else "Paused", since=0, handshake=0, issue=""))
                else:
                    net.down("wlwg" + slot)
                base = next((r for r in panels if r["id"] == cfg["default"]),
                            dict(profile=None, status="No profile", on=False, exit=None, since=0, handshake=0))
                self.state = {**self.state, **base, "defaultSlot": cfg["default"], "tunnels": panels,
                              "order": cfg.get("order", [])}
            # Deletion and port editors require a fully reconciled snapshot.
            self.state.pop("revision", None)
            self.log(message)
            self.wake.set()

    def tunnel(self, cfg, now):
        return self.tunnels["0"].check(cfg["profile"], cfg["on"], now)

    def sample(self, a, now, key):
        stats = net.stats(key)
        self.communication.observed[a["id"]] = stats.pop("_observed",set())
        bindings = stats.pop("_bindings", None)
        if bindings and a.get("accepting"):
            addr = ipaddress.IPv4Address(self.links[key].client).packed
            local = (addr[::-1] if sys.byteorder == "little" else addr).hex().upper()
            a["_listeners"] = {p: {n for ip,n in bound if ip in (local, "0"*8, "0"*32)}
                               for p,bound in bindings.items()}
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
                self.missing_scans.clear()
                self.local.close()
                self.communication.pool.close()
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
            if runtime.active and entry["profile"]:
                runtime.active["name"] = entry["profile"]["name"]
            if runtime.health.enabled != entry.get("monitor", True):
                runtime.health = Health()
                runtime.health.enabled = entry.get("monitor", True)
            attempts = runtime.health.attempts
            problem = ""
            try:
                status = (self.tunnel(cfg, now) if slot == "0" else
                          runtime.check(entry["profile"], entry["on"], now))
            except net.Failure as exc:
                net.down(runtime.dev)
                runtime.clear()
                if runtime.health.attempts == attempts:
                    runtime.health.backoff(now)
                if runtime.health.attempts == 1:
                    runtime.health.retry = now + 5
                runtime.health.record(now, None, None)
                status, problem = "Error", str(exc)
                issues.append(entry["profile"]["name"] + " · " + problem)
            with self.lock:
                if revision != self.tunnel_revision:
                    return
                reports[slot] = runtime.report(slot, entry["profile"], entry["on"], status, problem)
            reports[slot]["colour"] = entry.get("colour", "")
            reports[slot]["mappings"] = policies.public_rules(cfg, slot)
            if runtime.health.attempts > attempts:
                self.log(entry["profile"]["name"] + " · automatic recovery attempt " + str(runtime.health.attempts))
            if status in ("Stale", "Error", "Reconnecting"):
                self.failed.add(slot)
            elif status != "Connecting":
                self.failed.discard(slot)
            prev = next((t for t in self.state.get("tunnels", []) if t["id"] == slot), {})
            if entry["profile"] and prev.get("status") != status:
                self.log((entry["profile"] or {}).get("name", "Tunnel") + " · " + status)
        try:
            self.availability.update(reports, entries, now)
        except (sqlite3.Error, OSError):
            issues.append("Health history unavailable. Check the data volume.")
        public = dict(reports[cfg["default"]], defaultSlot=cfg["default"], revision=self.instance + "-" + str(revision), order=cfg.get("order", []), tunnels=[r for r in reports.values() if r["profile"]], time=now)
        try:
            items = net.inventory()
        except net.Failure as e:
            self.missing_scans.clear()
            self.local.close()
            self.communication.pool.close()
            self.clear_inbound()
            with self.lock:
                if revision == self.tunnel_revision:
                    self.state = {**self.state, **public, "docker": False, "issue": str(e)}
            return
        self.groups.apply(items)
        known = {a["name"] for a in items}
        ids = {a["id"] for a in items}
        changed = False
        for name, plan in list(cfg["isolation"].items()):
            if plan["id"] not in ids:
                try:
                    if isolation.retire(plan):
                        del cfg["isolation"][name]
                        if (name in self.recovery.records and name in cfg["apps"]
                                and name not in cfg.get("pendingStrict", [])):
                            cfg.setdefault("pendingStrict", []).append(name)
                        self.log(name + " · retired old isolation network")
                        changed = True
                except net.Failure:
                    issues.append("Could not retire LAN relay for " + name)
        records, lan = self.recovery.resolve(cfg, items, self.local, now, self.log)
        removed = self.prune_missing(cfg, known, now)
        for name in removed:
            records.pop(name, None)
            lan = [r for r in lan if r["name"] != name]
        if "pendingStrict" in cfg:
            cfg["pendingStrict"] = [n for n in cfg["pendingStrict"] if n in cfg["apps"]]
        changed = changed or cfg != self.config or lan != self.local.rules or any(
            name in self.recovery.records and rec["id"] != self.recovery.records[name]["id"]
            for name,rec in records.items())
        self.local.retained = set(records)
        self.local.replace_rules(lan)
        if changed or removed:
            for i, r in reports.items():
                r["mappings"] = policies.public_rules(cfg, i)
            with self.lock:
                save(self.file, cfg)
                self.config = copy.deepcopy(cfg)
                self.tunnel_revision += 1
                revision = self.tunnel_revision
                public["revision"] = self.instance + "-" + str(revision)
                for name in removed:
                    self.log(name + " · automatically removed expired network settings")
        self.recovery.commit(records)
        for name in set(cfg["apps"]) - known:
            items.append(dict(name=name, reason="Container missing", state="missing", mode="—",
                              image="Saved rule", networks=[], id=""))
        local_routes = self.communication.scan(items, cfg["apps"], cfg["isolation"], cfg.get("pendingStrict", ()))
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
            guard = selected and (guard or strict or name in cfg.get("pendingStrict", []))
            primary, backup = policies.bindings(cfg, name)
            held = selected and primary == policies.BLOCKED
            slot = primary if held else choose(primary, backup, reports, primary in self.failed)
            if held:
                guard = True
            mappings = [r for r in cfg["ports"].get(primary, []) if r["id"] == a["id"] and r["name"] == name]
            inbound = cfg["inbound"].get(primary)
            a.update(twoWay=bool(inbound and inbound["name"] == name and inbound["id"] == a["id"]),
                     accepting=False, mapped=len(mappings), held=held)
            status = "Blocked" if held else reports[slot]["status"]
            a.update(selected=selected, guard=guard, slot=primary, backup=backup, active=slot,
                     route="Unavailable" if a["reason"] else "Isolated" if strict else "Direct",
                     stats=None, error="")
            conflict = a.get("recoveryConflict", False)
            if conflict:
                a.update(error="The replacement does not match the saved app. Automatic access is paused.",
                         accepting=False, mapped=0, twoWay=False)
                status = "Blocked"
                if selected:
                    guard = a["guard"] = True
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
                        if not conflict and name in cfg.get("pendingStrict", []):
                            link.attach({"dns": "127.0.0.1", "mtu": 1280}, link.index, False)
                            plan = self.restore_strict(cfg, a)
                            isolated = strict = True
                            a.update(networks=[plan["network"]], managed=True, strict=True, lan=bool(plan["ports"]))
                            revision = self.tunnel_revision
                            public["revision"] = self.instance + "-" + str(revision)
                        if held or conflict:
                            link.attach({"dns": "127.0.0.1", "mtu": 1280}, link.index, False, strict=strict)
                        else:
                            link.attach(entries[slot]["profile"], link.index, status == "Connected",
                                        self.tunnels[slot].dev, strict, local_routes.get(a["id"],()))
                        a["route"] = "VPN" if status == "Connected" else "Blocked"
                        if plan and not isolated:
                            a["error"] = "Startup isolation changed. Review this app’s Docker networks."
                        if isolated and plan["ports"]:
                            try:
                                isolation.repair(plan)
                            except net.Failure:
                                a["lan"] = False
                                a["error"] = "LAN relay unavailable. Check for a host port conflict."
                        if not conflict and (a["twoWay"] or mappings) and primary == slot and a["route"] == "VPN" and guard:
                            base = (self.tunnels[slot].dev, link.dev, entries[slot]["profile"]["address"], link.client)
                            if a["twoWay"]:
                                forwards.append(base)
                            for rule in mappings:
                                forwards.append((*base, rule["proto"], rule["port"], rule["target"], rule["source"]))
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
        self.port_meter.observe(reports, items, forwards)
        try:
            public["local"] = self.local.scan(items)
        except Exception as exc:
            # A local relay failure must never take down VPN forwarding.
            self.local.close()
            public["local"] = dict(hosts=[], published=[], rules=[], issue="LAN relay unavailable")
            issues.append("LAN access unavailable · " + type(exc).__name__)
        for app in items:
            app.pop("_listeners", None)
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
            try:
                self.notifications.update(items)
            except OSError:
                issues.append("Cannot persist notifications. Check the data volume.")
            self.state = dict(public, apps=items, docker=True, events=list(self.events),
                              notifications=self.notifications.public())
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
