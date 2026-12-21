"""Parse data fields only. Never execute wg-quick hooks or echo key material."""
import base64
import ipaddress
import re


def provider_routes(field, value):
    """Recognize a narrow wg-quick policy template, never run or persist it."""
    commands = value.strip().removesuffix(";").split(";")
    operation = "add" if field == "postup" else "del"
    for cmd in commands:
        line = " ".join(cmd.split())
        rule = re.fullmatch(r"ip -([46]) rule " + operation +
                            r" from ([a-fA-F0-9.:/]+) table \d+ prio \d+", line)
        route = re.fullmatch(r"ip -([46]) route add default via ([a-fA-F0-9.:]+)"
                             r" dev [a-zA-Z0-9_.-]{1,15} table \d+", line)
        match = rule or (route if operation == "add" else None)
        if not match:
            return False
        try:
            if ipaddress.ip_interface(match[2]).version != int(match[1]):
                return False
        except ValueError:
            return False
    return True


def parse(raw, name):
    if not isinstance(raw, str) or not 0 < len(raw) <= 32768:
        raise ValueError("Choose a WireGuard configuration up to 32 KiB.")
    if not isinstance(name, str) or not 0 < len(name.strip()) <= 60:
        raise ValueError("Give the tunnel a name of 1 to 60 characters.")
    allowed = {"[interface]": {"address", "privatekey", "dns", "mtu", "listenport"},
               "[peer]": {"publickey", "presharedkey", "endpoint", "allowedips", "persistentkeepalive"}}
    interface, peers, section = {}, [], ""
    managed_routes = False
    for n, line in enumerate(raw.lstrip("\ufeff").splitlines(), 1):
        line = line.split("#")[0].strip()
        if not line or line.startswith(";"):
            continue
        if line.lower() in allowed:
            if line.lower() == "[interface]":
                if section:
                    raise ValueError("Use exactly one [Interface] at the start.")
                data = interface
            else:
                if not section:
                    raise ValueError("Place [Interface] above the peers.")
                data = {}
                peers.append(data)
            section = line.lower()
            continue
        k, sep, val = line.partition("=")
        k, val = k.strip().lower(), val.strip()
        if (section == "[interface]" and sep and k in ("postup", "postdown")
                and provider_routes(k, val)):
            managed_routes = True
            continue
        if not sep or not val or k not in allowed.get(section, set()):
            raise ValueError(f"Unsupported setting on line {n}. Scripts and custom routes are disabled.")
        if k in data:
            if k not in ("address", "dns", "allowedips"):
                raise ValueError(f"Duplicate field on line {n}.")
            val = data[k] + "," + val
        data[k] = val
    if not peers:
        raise ValueError("Add at least one [Peer] after [Interface].")
    validate_key(interface, "privatekey")
    parsed = [parse_peer(peer) for peer in peers]
    if len({peer["peer"] for peer in parsed}) != len(parsed):
        raise ValueError("Each peer needs a distinct PublicKey.")
    defaults = [peer for peer in parsed if "0.0.0.0/0" in peer["routes"]]
    if len(defaults) != 1:
        raise ValueError("Exactly one peer must include 0.0.0.0/0 in AllowedIPs.")
    routes = [route for peer in parsed for route in peer["routes"]]
    if len(set(routes)) != len(routes):
        raise ValueError("The same IPv4 route is assigned more than once.")
    primary = defaults[0]
    data = interface
    try:
        addresses = [ipaddress.ip_interface(x.strip()) for x in data["address"].split(",")]
        address = next(a.ip for a in addresses if a.version == 4)
        servers = [ipaddress.ip_address(x.strip()) for x in data.get("dns", "1.1.1.1").split(",")]
        dns = next(s for s in servers if s.version == 4)
        for ip in [address, dns]:
            if ip.is_loopback or ip.is_multicast or ip.is_unspecified or ip.is_link_local:
                raise ValueError
    except (KeyError, StopIteration, ValueError):
        raise ValueError("Check the IPv4 interface address and DNS server IPs.") from None
    mtu = data.get("mtu", "1380")
    if not valid(mtu, 1280, 1500):
        raise ValueError("Check MTU (1280-1500).")
    return dict(name=name.strip(), managed_routes=managed_routes, address=str(address), dns=str(dns), mtu=int(mtu),
                private=data["privatekey"], **primary,
                extra=[peer for peer in parsed if peer is not primary])


def validate_key(data, k):
    try:
        key = base64.b64decode(data.get(k, ""), validate=True)
        if len(key) != 32 or not any(key):
            raise ValueError
    except ValueError:
        raise ValueError(f"Missing or invalid {k}.") from None


def parse_peer(data):
    validate_key(data, "publickey")
    if "presharedkey" in data:
        validate_key(data, "presharedkey")
    try:
        networks = [ipaddress.ip_network(r.strip()) for r in data.get("allowedips", "").split(",")]
    except ValueError:
        raise ValueError("Check the AllowedIPs network prefixes in each peer.") from None
    routes = [str(net) for net in networks if net.version == 4]
    if not routes:
        raise ValueError("Each peer needs an IPv4 route in AllowedIPs.")
    host, _, port = data.get("endpoint", "").rpartition(":")
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]{0,252}", host) or not valid(port, 1, 65535):
        raise ValueError("Endpoint must be a hostname or IPv4 address with a port.")
    keep = data.get("persistentkeepalive", "25")
    if not valid(keep, 0, 65535):
        raise ValueError("Check PersistentKeepalive.")
    return dict(endpoint=data["endpoint"], peer=data["publickey"], routes=routes,
                psk=data.get("presharedkey"), keep=int(keep))


def valid(s, low, high):
    return re.fullmatch("[0-9]{1,5}", s) and low <= int(s) <= high


def public(profile):
    if not profile:
        return None
    result = {k: profile[k] for k in ("name", "endpoint", "dns", "mtu", "address")}
    result["managedRoutes"] = profile.get("managed_routes", False)
    return result


def wire(profile):
    lines = ["[Interface]", "PrivateKey = " + profile["private"]]
    for peer in [profile, *profile.get("extra", [])]:
        lines.extend(["[Peer]", "PublicKey = " + peer["peer"], "Endpoint = " + peer["endpoint"],
                      "AllowedIPs = " + ", ".join(peer.get("routes", ["0.0.0.0/0"])),
                      f"PersistentKeepalive = {peer['keep']}"])
        if peer["psk"]:
            lines.append("PresharedKey = " + peer["psk"])
    return "\n".join(lines) + "\n"
