"""Recognise Docker replacements without granting access based on display groups."""
import copy
import json
import re
from collections import Counter

import isolation
import network as net

WINDOW = 24 * 3600


def repository(image):
    # Keep registry ports, ignore tags and digest pins.
    path = image.split("@", 1)[0]
    head, sep, tail = path.rpartition("/")
    path = head + sep + tail.split(":", 1)[0]
    if not path or path == "sha256" or re.fullmatch("[a-f0-9]{64}", path):
        return ""
    return path.removeprefix("docker.io/").removeprefix("library/")


def identity(app):
    return dict(id=app["id"], image=repository(app.get("image", "")),
                project=app.get("project",""), service=app.get("service",""),
                replica=app.get("replica",""), none=app.get("mode") == "none")


def matches(old, app):
    target = identity(app)
    return bool(old["image"]) and all(old[k] == target[k] for k in target if k != "id")


def gone(identifier):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", identifier):
        return False
    try:
        return isolation.request("GET", "/containers/" + identifier + "/json", missing=True) is None
    except net.Failure:
        return False


def references(cfg):
    return [*cfg["inbound"].values(), *(r for rows in cfg["ports"].values() for r in rows)]


def rename(cfg, old, new):
    for field in ("apps","bindings"):
        if old in cfg[field]:
            cfg[field][new] = cfg[field].pop(old)
    if old in cfg.get("pendingStrict", []):
        cfg["pendingStrict"].remove(old)
        cfg["pendingStrict"].append(new)


class Recovery:
    def __init__(self, folder, save):
        self.path, self.save = folder/"recovery.json", save
        self.records = json.loads(self.path.read_text()) if self.path.exists() else {}

    def commit(self, records):
        if records != self.records:
            self.save(self.path, records)
            self.records = records

    def remember(self, apps, names):
        # Capture before an update can remove the original, including between polls.
        records = dict(self.records)
        for a in apps:
            if a["name"] in names and a.get("id") and not a.get("recoveryConflict"):
                records[a["name"]] = identity(a)
        self.commit(records)

    def forget(self, name, local):
        local.replace_rules([r for r in local.rules if r["name"] != name])
        self.commit({n:v for n,v in self.records.items() if n != name})

    def resolve(self, cfg, items, local, now, log):
        current = {a["name"]:a for a in items}
        ids = {a["id"] for a in items}
        rules = copy.deepcopy(local.rules)
        refs = references(cfg) + rules
        wanted = set(cfg["apps"]) | {r["name"] for r in rules}
        records = {n:dict(v) for n,v in self.records.items() if n in wanted}
        claimed = set()
        counts = Counter((r["project"], r["service"], r["replica"]) for r in records.values())
        for name in sorted(wanted):
            a = current.get(name)
            old = records.get(name)
            pinned = [r for r in refs if r["name"] == name]
            plan = cfg["isolation"].get(name)
            if not old:
                # First run on older installations. Only trust a matching original ID.
                if a and all(r.get("id")==a["id"] for r in pinned) and (not plan or plan["id"]==a["id"]):
                    records[name] = identity(a)
                elif a:
                    a["recoveryConflict"] = True
                continue
            if a and a["id"] == old["id"]:
                old.pop("missing", None)
                continue
            if not a:
                old.setdefault("missing", now)
                # Compose can change its generated names. Never guess a replica,
                # use a temporary staging name, or steal another app's assignment.
                key = old["project"], old["service"], old["replica"]
                if all(key) and counts[key] == 1 and old["id"] not in ids:
                    candidates = [v for v in items if matches(old,v) and v["name"] not in wanted
                                  and v["name"] not in claimed and v["state"]=="running"
                                  and not re.match(r"^[a-f0-9]{12,64}[_-]", v["name"])]
                    if len(candidates) == 1:
                        a = candidates[0]
            if not a:
                continue
            if (not matches(old,a) or old["id"] in ids or plan or
                    a["mode"] == "host" or a["mode"].startswith("container:") or
                    any(r.get("id") not in (old["id"],a["id"]) for r in pinned)):
                a["recoveryConflict"] = True
                continue
            # Don't transfer an inbound rule while the original is still present.
            if not gone(old["id"]):
                a["recoveryConflict"] = True
                continue
            if a["state"] == "running":
                if a.get("reason"):
                    a["recoveryConflict"] = True
                    continue
                try:
                    net.namespace(a)
                except net.Failure:
                    a["recoveryConflict"] = True
                    continue
            new = a["name"]
            claimed.add(new)
            if name != new:
                rename(cfg,name,new)
            for r in pinned:
                r.update(name=new,id=a["id"])
            records.pop(name)
            records[new] = identity(a)
            log(new+" · recognised Docker replacement and restored saved assignments")
        # Retain known LAN rules across the gap, without any active listener.
        for name, rec in list(records.items()):
            if (name not in cfg["apps"] and name not in current and now-rec.get("missing",now)>=WINDOW
                    and gone(name)):
                rules = [r for r in rules if r["name"] != name]
                del records[name]
                log(name+" · removed expired LAN settings")
        return records, rules
