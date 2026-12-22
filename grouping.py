"""Find UI groups from Docker metadata without changing Docker or routing identity."""
from collections import defaultdict
import json
from pathlib import PurePosixPath
import re

NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_. -]{0,79}")
PROJECT = "com.docker.compose.project"
LABELS = ("io.wayline.group", "com.docker.stack.namespace", "io.casaos.app.id",
          "casaos.app.id", "io.casaos.app", "casaos.app", "io.casaos.app.name",
          "casaos.app.name", "com.docker.swarm.service.name")


def metadata(labels):
    """Read known labels only. Never publish Compose paths or arbitrary labels."""
    tags = {}
    for field in LABELS:
        value = labels.get(field, "")
        if (isinstance(value, str) and NAME.fullmatch(value)
                and value.lower() not in {"true", "false", "none", "null"}):
            tags[field] = value
    wd = labels.get(PROJECT + ".working_dir") or ""
    if not wd:
        wd = str(PurePosixPath((labels.get(PROJECT + ".config_files") or "").split(",")[0]).parent)
    for prefix in ("/var/lib/casaos/apps/", "/DATA/AppData/"):
        if wd.startswith(prefix):
            parts = PurePosixPath(wd[len(prefix):]).parts
            if parts and NAME.fullmatch(parts[0]) and parts[0].lower() not in {
                    "apps", "docker", "stacks", "compose", "shared", "config", "data"}:
                tags["folder"] = prefix + parts[0]
            break
    return tags


def detect(apps):
    """Use project identities first. Join projects only on corroborating evidence."""
    tags = {a["name"]: a.pop("_group", {}) for a in apps}
    projects, folders = defaultdict(list), defaultdict(set)
    by_name = {a["name"]: a for a in apps}
    for a in apps:
        t = tags[a["name"]]
        project = a.get("project") or ""
        if project:
            projects[project].append(a)
            if t.get("folder"):
                folders[t["folder"]].add(project)
        a["autoGroup"] = project
        a["groupReason"] = "Compose" if project else "Individual"

    def assign(a, key, why):
        a["autoGroup"], a["groupReason"] = key, why

    for project, members in projects.items():
        # Follow a stack label even when it's only present on its main service.
        for field in LABELS[:-1]:
            values = {tags[a["name"]][field] for a in members if field in tags[a["name"]]}
            if len(values) == 1:
                for a in members:
                    assign(a, next(iter(values)), "Stack label")
                break

    for a in apps:
        t, folder = tags[a["name"]], tags[a["name"]].get("folder")
        if not a["autoGroup"]:
            field = next((k for k in LABELS if k in t), None)
            if field:
                assign(a, t[field], "Stack label")
        if not folder or a["groupReason"] == "Stack label":
            continue
        candidates = folders[folder]
        if folder.startswith("/var/lib/casaos/apps/"):
            assign(a, folder.rsplit("/", 1)[1], "CasaOS app")
        elif len(candidates) > 1:
            # A separate companion project beneath the same AppData directory
            # must also use the main project's exact prefix and a delimiter.
            parents = [p for p in candidates if a["name"].startswith((p+"-", p+"_"))
                       and len(projects[p]) > len(projects.get(a.get("project"), []))]
            if len(parents) == 1 and len(projects.get(a.get("project"), [])) <= 1:
                assign(a, projects[parents[0]][0]["autoGroup"], "App folder + name")
        elif len(candidates) == 1 and not a["autoGroup"]:
            assign(a, next(iter(candidates)), "App folder")

    for a in apps:
        if a["autoGroup"]:
            continue
        owner = a.get("mode", "").removeprefix("container:")
        if a.get("mode","").startswith("container:"):
            parent = by_name.get(owner)
            if not parent and len(owner) >= 12:
                hits = [p for p in apps if p["id"].startswith(owner)]
                parent = hits[0] if len(hits) == 1 else None
            if parent and parent is not a:
                if not parent["autoGroup"]:
                    assign(parent, parent["name"], "Shared container network")
                assign(a, parent["autoGroup"], "Shared container network")
                continue
        candidates = [p for p in projects if p+"_default" in a.get("networks", [])
                      and a["name"].startswith((p+"-", p+"_"))]
        if len(candidates) == 1:
            assign(a, projects[candidates[0]][0]["autoGroup"], "Project network + name")
    return apps


class Groups:
    def __init__(self, folder, save):
        self.file, self.save = folder/"groups.json", save
        self.custom = json.loads(self.file.read_text()) if self.file.exists() else {}

    def apply(self, apps):
        for a in apps:
            manual = self.custom.get(a["name"])
            a["groupOverride"] = manual
            a["displayProject"] = manual if manual is not None else a.get("autoGroup", a.get("project",""))

    def update(self, data, apps):
        changes = data.get("changes")
        if not isinstance(changes, list) or not changes:
            raise ValueError("Select at least one service.")
        updated = dict(self.custom)
        current = {a["id"]: a for a in apps if a.get("id")}
        for item in changes:
            if not isinstance(item, dict) or not isinstance(item.get("id"), str) or item["id"] not in current:
                raise ValueError("A service changed. Reopen Groups.")
            name = current[item["id"]]["name"]
            target = item.get("group", False)
            if target is None:
                updated.pop(name, None)
            elif isinstance(target, str) and (not target or NAME.fullmatch(target)):
                updated[name] = target
            else:
                raise ValueError("Use a group name up to 80 characters with letters, digits, spaces, dots, hyphens or underscores.")
        try:
            self.save(self.file, updated)
        except OSError:
            raise ValueError("Could not save groups. Check the data volume.") from None
        self.custom = updated
