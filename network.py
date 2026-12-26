"""One private gateway namespace, one veth pair per selected Docker sandbox."""
import grouping
import app_links
import sys
import http.client
import ipaddress
import json
import os
import re
import socket
import subprocess as sp
import time
from pathlib import Path
from profile_wg import wire

TABLE = "51876"
MARK = "0x574c"
WG = "wlwg0"
DEV = "wltun0"


class Failure(Exception):
    pass


def run(args, data=None, optional=False):
    try:
        result = sp.run(args, input=data, capture_output=True, text=True, timeout=7,
                        env={**os.environ, "WG_ENDPOINT_RESOLUTION_RETRIES": "1"})
    except (OSError, sp.TimeoutExpired):
        raise Failure(f"{args[0]} unavailable or timed out") from None
    if result.returncode:
        if optional:
            return ""
        # Never put raw wg output (possibly containing key material) in logs or API.
        msg = "check keys and endpoint resolution" if "wg" in args else result.stderr.split("\n")[0][:140]
        raise Failure(f"{args[0]} failed · {msg}")
    return result.stdout.strip()


class Engine(http.client.HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(4)
        self.sock.connect("/var/run/docker.sock")


def docker(path):
    conn = Engine("localhost")
    try:
        conn.request("GET", path)
        res = conn.getresponse()
        if res.status != 200:
            raise Failure(f"Docker returned HTTP {res.status}")
        return json.load(res)
    except (OSError, http.client.HTTPException, ValueError):
        raise Failure("Cannot read the Docker socket.") from None
    finally:
        conn.close()


def inventory():
    bridges = {n["Name"] for n in docker("/networks") if n["Driver"] == "bridge"}
    out = []
    for item in docker("/containers/json?all=1"):
        if (item.get("Labels") or {}).get("io.wayline.gateway") == "true":
            continue
        mode = item["HostConfig"]["NetworkMode"]
        networks = item["NetworkSettings"]["Networks"] or {}
        state = item["State"]
        exit_match = re.match(r"Exited \((\d+)\)", item.get("Status", ""))
        name = item["Names"][0].lstrip("/")
        reason = ""
        if state != "running":
            reason = state.capitalize()
        elif mode == "none":
            pass
        elif mode == "host" or mode.startswith("container:") or not networks or not set(networks) <= bridges:
            reason = "Needs an independent Docker bridge network"
        labels = item.get("Labels") or {}
        icon = labels.get("icon") or labels.get("casaos.icon") or labels.get("io.casaos.icon") or ""
        valid_icon = re.fullmatch(r"https://[a-zA-Z0-9.-]+/[a-zA-Z0-9_.,/@%+=~-]{1,600}", icon)
        out.append(dict(_links=app_links.endpoints(item), _group=grouping.metadata(labels), strict=mode == "none", icon=icon if valid_icon else "", name=name, id=item["Id"], image=item["Image"], state=state, mode=mode,
                        exitCode=int(exit_match[1]) if exit_match else None,
                        project=labels.get("com.docker.compose.project", ""),
                        service=labels.get("com.docker.compose.service", ""),
                        replica=labels.get("com.docker.compose.container-number", ""),
                        reason=reason, networks=list(networks)))
    return grouping.detect(sorted(out, key=lambda a: a["name"].lower()))


def namespace(item):
    detail = docker("/containers/" + item["id"] + "/json")
    key = detail["NetworkSettings"]["SandboxKey"].split("/")[-1]
    if ((detail["HostConfig"]["NetworkMode"] == "none") != (item["mode"] == "none")
            or not re.fullmatch("[0-9a-f]{12,64}", key) or not detail["State"]["Running"]
            or detail["HostConfig"]["NetworkMode"].startswith(("host", "container:"))
            or detail["HostConfig"]["Privileged"] or
            set(detail["HostConfig"].get("CapAdd") or []) & {"NET_ADMIN", "SYS_ADMIN", "ALL", "CAP_NET_ADMIN", "CAP_SYS_ADMIN"}):
        raise Failure("Requires an unprivileged app with its own network namespace")
    path = Path("/run/netns") / key
    if not path.exists() or path.samefile("/proc/self/ns/net"):
        raise Failure("Docker network namespace unavailable")
    return key


def ns(key):
    return ["nsenter", "--net=/run/netns/" + key, "--"]


def stats(key):
    output = run(ns(key) + ["sh", "-c", "cat /proc/net/dev; echo END; cat /proc/net/tcp /proc/net/tcp6 /proc/net/udp /proc/net/udp6 2>/dev/null || true"])
    devices, sockets = output.split("END\n", 1)
    counters = {}
    rx = tx = packets_in = packets_out = drops = errors = tcp = udp = 0
    for line in devices.splitlines():
        dev, sep, nums = line.partition(":")
        if not sep or dev.strip() == "lo":
            continue
        v = list(map(int, nums.split()))
        counters[dev.strip()] = (v[0], v[8])
        rx += v[0]
        tx += v[8]
        packets_in += v[1]
        packets_out += v[9]
        drops += v[3] + v[11]
        errors += v[2] + v[10]
    # TCP has a "retrnsmt" header too. UDP tables end with a drops column.
    observed = set()
    is_udp = False
    listening = {"tcp":set(), "udp":set()}
    bindings = {"tcp":set(), "udp":set()}
    for line in sockets.splitlines():
        fields = line.split()
        if "local_address" in line:
            is_udp = "drops" in line
        elif len(fields) > 3:
            if fields[3] in ("01","02") and len(observed)<256:
                raw,_,remote = fields[2].partition(":")
                if len(raw) in (8,32) and remote!="0000":
                    data = bytes.fromhex(raw)
                    if sys.byteorder=="little":
                        data = b"".join(data[i:i+4][::-1] for i in range(0,len(data),4))
                    if len(data)==4 or data[:12]==b"\x00"*10+b"\xff\xff":
                        peer = str(ipaddress.ip_address(data[-4:]))
                        if app_links.private(peer):
                            observed.add((peer,int(remote,16)))
            if fields[3] == ("07" if is_udp else "0A"):
                address, _, port = fields[1].partition(":")
                if (len(address) == 8 and not address.endswith("7F")) or address == "0"*32:
                    listening["udp" if is_udp else "tcp"].add(int(port, 16))
                    bindings["udp" if is_udp else "tcp"].add((address, int(port, 16)))
            if is_udp:
                udp += 1
            elif fields[3] == "01":
                tcp += 1
    return dict(_observed=observed, _bindings=bindings, listening={k: sorted(v)[:48] for k,v in listening.items()}, devices=counters, rx=rx, tx=tx, packetsIn=packets_in, packetsOut=packets_out,
                drops=drops, errors=errors, tcp=tcp, udp=udp)


GATEWAY = """
add table inet wl_gateway
delete table inet wl_gateway
table inet wl_gateway {
 chain ingress {
  type filter hook input priority filter; policy accept;
  iifname "wlv*" drop
  iifname "wlwg*" ct state established,related accept
  iifname "wlwg*" drop
 }
 chain transit {
  type filter hook forward priority filter; policy drop;
  iifname "wlv*" oifname "wlwg*" meta nfproto ipv4 accept
  iifname "wlwg*" oifname "wlv*" ct direction reply ct state established,related accept
  # INBOUND
 }
 chain inbound_nat {
  type nat hook prerouting priority dstnat; policy accept;
  # FORWARDS
 }
 chain wl_snat {
  type nat hook postrouting priority srcnat; policy accept;
  oifname "wlwg*" masquerade
 }
}
"""


def forwarding(routes):
    destinations, allow = [], []
    for dev, veth, local, client, *mapping in sorted(routes):
        if not re.fullmatch("wlwg[0-9]{1,2}", dev) or not re.fullmatch("wlv[a-f0-9]{11}", veth):
            raise Failure("Unexpected interface in the inbound rules.")
        ip = ipaddress.IPv4Address(client)
        to = str(ip)
        match = filtered = "meta l4proto { tcp, udp }"
        if mapping:
            proto, port, target, source = mapping
            if proto not in ("tcp", "udp") or any(type(n) is not int or not 1 <= n <= 65535 for n in (port, target)):
                raise Failure("Invalid inbound port.")
            src = f"ip saddr {ipaddress.IPv4Network(source)} " if source != "0.0.0.0/0" else ""
            match = f"{src}{proto} dport {port}"
            # Recheck both ends after NAT, including established flows after an edit.
            filtered = f"{src}{proto} dport {target} ct original proto-dst {port}"
            to = f"{ip}:{target}"
        destinations.append(f'iifname "{dev}" ip daddr {ipaddress.IPv4Address(local)} '
                            f'{match} counter dnat ip to {to}')
        allow.append(f'iifname "{dev}" oifname "{veth}" ip daddr {ip} '
                     f'ct status dnat {filtered} counter accept')
    rules = GATEWAY.replace("# FORWARDS", "\n  ".join(destinations)).replace("# INBOUND", "\n  ".join(allow))
    run(["nft", "-f", "-"], rules)


def firewall(dns, mtu, routes=()):
    keep,allow = app_links.filters(routes)
    # TCP picks its advertised MSS before OUTPUT marks reroute the SYN.
    # Bound the return segment size to the tunnel, allowing extra path overhead.
    mss = min(1280, mtu - 40)
    # Replace atomically. Direct IPv4 and IPv6 egress remain denied even if
    # the link or its policy route vanishes. Preserve inbound service replies.
    return f"""
add table inet wl_guard
delete table inet wl_guard
table inet wl_guard {{
 chain dns_out {{
  type nat hook output priority -110; policy accept;
  {app_links.redirects(routes)}
  ip daddr 127.0.0.0/8 meta l4proto {{ udp, tcp }} th dport 53 dnat ip to 127.0.0.1:53647
  ip daddr != 127.0.0.0/8 meta l4proto {{ udp, tcp }} th dport 53 dnat ip to {dns}
 }}
 chain remember_inbound {{
  type filter hook prerouting priority mangle; policy accept;
  iifname "{DEV}" ct direction original ct mark set {MARK}
 }}
 chain select_path {{
  type route hook output priority -90; policy accept;
  ct direction reply ct mark {MARK} meta mark set {MARK} return
  ct direction reply return
  {keep}
  ip daddr != 127.0.0.0/8 counter meta mark set {MARK}
 }}
 chain deny_direct {{
  type filter hook postrouting priority filter; policy drop;
  oifname "{DEV}" meta nfproto ipv4 tcp flags & syn == syn tcp option maxseg size > {mss} tcp option maxseg size set {mss} counter
  ct direction reply ct mark {MARK} oifname != "{DEV}" drop
  ct direction reply accept
  ip daddr 127.0.0.11 drop
  oifname "lo" accept
  {allow}
  oifname "{DEV}" meta nfproto ipv4 counter accept
  counter drop
 }}
 chain wl_snat {{
  type nat hook postrouting priority srcnat; policy accept;
  oifname "{DEV}" masquerade
 }}
}}
"""


def table(dev):
    return str(int(TABLE) + int(dev[4:]))


def down(dev=WG):
    run(["ip", "link", "delete", dev], optional=True)


def up(profile, dev=WG):
    run(["nft", "-f", "-"], GATEWAY)
    down(dev)
    run(["ip", "link", "add", dev, "type", "wireguard"])
    try:
        run(["wg", "setconf", dev, "/dev/stdin"], wire(profile))
        run(["ip", "addr", "add", profile["address"] + "/32", "dev", dev])
        run(["ip", "link", "set", dev, "mtu", str(profile["mtu"]), "up"])
        run(["ip", "route", "replace", "default", "dev", dev, "table", table(dev)])
    except Failure:
        down(dev)
        raise


def handshake(primary, dev=WG):
    for line in run(["wg", "show", dev, "latest-handshakes"]).splitlines():
        key, timestamp = line.split()
        if key == primary:
            return int(timestamp)
    raise Failure("WireGuard has no full-tunnel peer.")


def peer_endpoint(primary, dev=WG):
    for line in run(["wg", "show", dev, "endpoints"]).splitlines():
        key, endpoint = line.split()
        if key == primary:
            return endpoint
    return None


def stimulate(dns, dev=WG):
    # A small forced packet initiates/rekeys the tunnel even with an idle client.
    run(["ping", "-I", dev, "-c", "1", "-W", "1", dns], optional=True)


def route_args():
    return ["pref", "11876", "fwmark", MARK, "lookup", TABLE]


class Link:
    def __init__(self, key):
        self.key = key
        self.prefix = ns(key)
        self.dev = "wlv" + key[:11]
        self.proxy = None
        self.signature = None

    def inner(self, cmd, *args, **kwargs):
        return run(self.prefix + cmd, *args, **kwargs)

    def owned(self):
        return bool(self.inner(["nft", "list", "table", "inet", "wl_guard"], optional=True))

    def stop_proxy(self):
        if self.proxy and self.proxy.poll() is None:
            self.proxy.terminate()
            try:
                self.proxy.wait(1)
            except sp.TimeoutExpired:
                self.proxy.kill()
                self.proxy.wait()
        self.proxy = None

    def clear_link(self):
        self.signature = None
        self.stop_proxy()
        self.inner(["ip", "rule", "del", *route_args()], optional=True)
        self.inner(["ip", "link", "del", DEV], optional=True)
        run(["ip", "rule", "del", "pref", "11876", "iif", self.dev], optional=True)
        run(["ip", "link", "del", self.dev], optional=True)

    def detach(self):
        if self.owned():
            self.clear_link()
            self.inner(["nft", "delete", "table", "inet", "wl_guard"])

    def route_ok(self):
        result = self.inner(["ip", "-4", "route", "get", "192.0.2.254", "mark", MARK], optional=True)
        return " dev " + DEV + " " in result

    def attach(self, profile, index, enabled, dev=WG, strict=False, routes=()):
        if strict:
            # Strict apps never acquire exceptions on Docker interfaces.
            routes = tuple(r for r in routes if r[1] in ("self","relay-tcp","relay-udp")) if enabled else ()
        signature = (profile["dns"], profile["mtu"], index, enabled, dev, strict, routes)
        owned = self.owned()
        if owned and self.signature and self.signature[:-1] == signature[:-1]:
            if self.signature != signature:
                # Apply a peer change atomically without rebuilding the VPN link.
                self.inner(["nft","-f","-"],firewall(profile["dns"],profile["mtu"],routes))
                if enabled and app_links.dns_flags(routes) != app_links.dns_flags(self.signature[-1]):
                    self.stop_proxy()
                    self.start_proxy(profile,routes)
                self.signature = signature
            if not enabled:
                return
            if (self.proxy and self.proxy.poll() is None and
                    self.inner(["ip", "link", "show", DEV], optional=True) and
                    run(["ip", "link", "show", self.dev], optional=True) and self.route_ok()):
                return
        if not owned and self.inner(["ip", "link", "show", DEV], optional=True):
            raise Failure("A conflicting wltun0 interface exists.")
        self.inner(["nft", "-f", "-"], firewall(profile["dns"], profile["mtu"], routes))
        self.clear_link()
        if not enabled:
            self.signature = signature
            return
        addr = ipaddress.IPv4Address("198.18.0.0") + 4 * index
        gateway, client = str(addr + 1), str(addr + 2)
        self.client = client
        run(["ip", "link", "add", self.dev, "type", "veth", "peer", "name", DEV, "netns", self.key])
        run(["ip", "addr", "add", gateway + "/30", "dev", self.dev])
        mtu = str(profile["mtu"])
        run(["ip", "link", "set", self.dev, "mtu", mtu, "up"])
        run(["ip", "rule", "add", "pref", "11876", "iif", self.dev, "lookup", table(dev)])
        self.inner(["ip", "addr", "add", client + "/30", "dev", DEV])
        self.inner(["ip", "link", "set", DEV, "mtu", mtu, "up"])
        self.inner([sys.executable, str(Path(__file__).with_name("reverse_path.py"))])
        self.inner(["ip", "route", "replace", "default", "via", gateway, "dev", DEV, "table", TABLE])
        self.inner(["ip", "rule", "add", *route_args()])
        if strict or not self.inner(["ip","route","show","default"]).strip():
            # Docker none has no default route for the first packet before OUTPUT.
            self.inner(["ip", "route", "replace", "default", "via", gateway, "dev", DEV])
        if not self.route_ok():
            raise Failure("Policy route did not resolve through the VPN link.")
        self.start_proxy(profile,routes)
        self.signature = signature

    def start_proxy(self,profile,routes):
        self.proxy = sp.Popen(self.prefix + [
            "dnsmasq", "--keep-in-foreground", "--conf-file=/dev/null", "--no-hosts",
            "--no-resolv", "--no-poll", "--bind-interfaces", "--listen-address=127.0.0.1",
            *app_links.dns_flags(routes),
            "--port=53647", "--server=" + profile["dns"], "--pid-file=", "--log-facility=-"
        ], stdout=sp.DEVNULL, stderr=sp.DEVNULL)
        time.sleep(.04)
        if self.proxy.poll() is not None:
            raise Failure("DNS forwarder could not start on 127.0.0.1:53647.")
