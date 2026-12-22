"""Validated changes for profile removal and VPN-side inbound routing."""
import ipaddress

BLOCKED = "blocked"


def entries(cfg):
    return {i: v for i, v in {"0": cfg, **cfg["extra"]}.items() if v.get("profile")}


def bindings(cfg, name):
    return cfg["bindings"].get(name, [cfg["default"], ""])


def forget_ports(cfg, slot, name=None):
    if name is None or cfg["inbound"].get(slot, {}).get("name") == name:
        cfg["inbound"].pop(slot, None)
    rest = [r for r in cfg["ports"].get(slot, []) if name is not None and r["name"] != name]
    if rest:
        cfg["ports"][slot] = rest
    else:
        cfg["ports"].pop(slot, None)


def validate_rules(cfg, slot, rules, apps):
    if slot not in entries(cfg) or not isinstance(rules, list) or len(rules) > 256:
        raise ValueError("Choose a VPN and up to 256 mappings.")
    taken, result = {}, []
    for rule in rules:
        if not isinstance(rule, dict):
            raise ValueError("Invalid mapping.")
        name = rule.get("name")
        app = apps.get(name) if isinstance(name, str) else None
        if (not app or app.get("recoveryConflict") or not app.get("id") or rule.get("id") != app["id"]
                or not cfg["apps"].get(name) or bindings(cfg, name)[0] != slot):
            raise ValueError("Choose an app with this primary VPN and Guard enabled. Refresh if it changed.")
        owner = dict(name=name, id=app["id"])
        proto = rule.get("proto")
        if proto == "all":
            if len(rules) != 1:
                raise ValueError("All ports needs exclusive use of this VPN. Use individual mappings to share it.")
            return [dict(owner, proto="all")]
        port, target = rule.get("port"), rule.get("target")
        if proto not in ("tcp", "udp") or any(type(n) is not int or not 1 <= n <= 65535 for n in (port, target)):
            raise ValueError("Select TCP or UDP and enter port numbers from 1 to 65535.")
        source = rule.get("source") or "0.0.0.0/0"
        try:
            if not isinstance(source, str):
                raise ValueError()
            source = str(ipaddress.IPv4Network(source.strip(), strict=True))
        except ValueError:
            raise ValueError("Use a source IPv4 address or network such as 192.0.2.0/24.") from None
        if (proto, port) in taken:
            raise ValueError(f"{proto.upper()} {port} is already assigned to {taken[proto, port]}.")
        taken[proto, port] = name
        result.append(dict(owner, proto=proto, port=port, target=target, source=source))
    return result


def set_rules(cfg, slot, rules, apps):
    rows = validate_rules(cfg, slot, rules, apps)
    forget_ports(cfg, slot)
    if rows and rows[0]["proto"] == "all":
        cfg["inbound"][slot] = {k: rows[0][k] for k in ("name", "id")}
    elif rows:
        cfg["ports"][slot] = rows


def public_rules(cfg, slot):
    owner = cfg["inbound"].get(slot)
    return [dict(owner, proto="all")] if owner else cfg["ports"].get(slot, [])


def remove(cfg, slot, data):
    available = entries(cfg)
    if slot not in available or data.get("confirm") is not True:
        raise ValueError("Confirm which VPN to delete.")
    name = available.pop(slot)["profile"]["name"]
    default = cfg["default"]
    if default == slot:
        default = data.get("default") if available else "0"
        if available and (not isinstance(default, str) or default not in available):
            raise ValueError("Select a remaining VPN as the new default.")
    action = data.get("action")
    move = data.get("destination")
    primary = [n for n in cfg["apps"] if bindings(cfg, n)[0] == slot]
    if primary:
        if action not in ("move", "block", "direct"):
            raise ValueError("Choose how to handle the assigned apps.")
        if action == "move" and (not isinstance(move, str) or move not in available):
            raise ValueError("Choose another primary VPN.")
        if action == "direct" and data.get("allowDirect") is not True:
            raise ValueError("Acknowledge the direct internet connection first.")
    for app in list(cfg["apps"]):
        current, backup = bindings(cfg, app)
        if current == slot:
            if action == "direct":
                del cfg["apps"][app]
                cfg["bindings"].pop(app, None)
                if app not in cfg["cleanup"]:
                    cfg["cleanup"].append(app)
                continue
            current = move if action == "move" else BLOCKED
            cfg["apps"][app] = True
            if current == BLOCKED or backup == current:
                backup = ""
        cfg["bindings"][app] = [current, "" if backup == slot else backup]
    forget_ports(cfg, slot)
    cfg["order"] = [i for i in cfg.get("order", []) if i != slot]
    cfg["default"] = default
    if slot == "0":
        cfg.update(profile=None, on=False)
        for k in ("monitor", "colour"):
            cfg.pop(k, None)
    else:
        del cfg["extra"][slot]
    return name, primary
