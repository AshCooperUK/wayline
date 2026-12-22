"""One record per active app issue. An observed recovery retires its ID."""
import json
import secrets
import time


class Notifications:
    def __init__(self, folder, save):
        self.path = folder / "notifications.json"
        self.save = save
        self.active = []
        self.dirty = False
        try:
            rows = json.loads(self.path.read_text())
            if isinstance(rows, list) and all(isinstance(r, dict) and
                    {"id", "key", "name", "message", "kind", "since", "read", "dismissed"} <= r.keys()
                    and isinstance(r["key"], str) for r in rows):
                self.active = rows
        except (OSError, ValueError):
            pass

    def update(self, apps):
        previous = {r["key"]: r for r in self.active}
        current = []
        for a in apps:
            reason = a.get("reason") if a.get("selected") else ""
            error = a.get("error")
            if not (error or reason):
                continue
            kind, message = "warning", error or reason + " · protection unverified"
            if not error and a["state"] == "missing":
                kind, message = "missing", "Container missing · VPN assignment saved"
            elif not error and a["state"] == "exited":
                code = a.get("exitCode")
                if code in (0, 143):
                    kind, message = "info", "Stopped · VPN assignment saved"
                elif code is not None:
                    message = f"Exited with code {code} · check the container logs"
            key = json.dumps([a["name"], a["id"], kind, message, a.get("exitCode")])
            if key in previous:
                current.append(previous[key])
            else:
                current.append(dict(key=key, id=secrets.token_hex(12), name=a["name"],
                                    message=message, kind=kind, since=int(time.time()),
                                    read=False, dismissed=False))
        current.sort(key=lambda r: (-r["since"], r["name"]))
        self.dirty |= current != self.active
        self.active = current
        if self.dirty:
            self.save(self.path, current)
            self.dirty = False

    def public(self):
        return [{k: v for k, v in r.items() if k != "key"} for r in self.active]

    def acknowledge(self, data):
        action, ids = data.get("action"), data.get("ids")
        if (action not in ("read", "dismiss", "restore") or not isinstance(ids, list)
                or not ids or not all(isinstance(i, str) for i in ids)):
            raise ValueError("Select a notification.")
        ids = set(ids)
        rows = [dict(r) for r in self.active]
        for row in rows:
            if row["id"] in ids:
                row["read"] = True
                if action != "read":
                    row["dismissed"] = action == "dismiss"
        if rows != self.active:
            self.save(self.path, rows)
            self.active = rows
            self.dirty = False
