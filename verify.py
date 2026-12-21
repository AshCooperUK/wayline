"""Run a fresh measurement in an app's actual network namespace."""
import io
import ipaddress
import json
import subprocess
import sys
import secrets
import tarfile
import threading
import time

import network as net
import vpn_exit as vpn

gate = threading.BoundedSemaphore(3)


def resolver(container_id):
    conn = net.Engine("localhost")
    try:
        conn.request("GET", "/containers/" + container_id + "/archive?path=/etc/resolv.conf")
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError("Cannot read the app resolver.")
        with tarfile.open(fileobj=io.BytesIO(response.read(65536)), mode="r:") as archive:
            member = archive.next()
            if not member or not member.isfile() or member.size > 16384:
                raise ValueError("Unexpected resolver configuration.")
            for line in archive.extractfile(member).read().decode().splitlines():
                fields = line.split()
                if len(fields) > 1 and fields[0] == "nameserver":
                    return str(ipaddress.IPv4Address(fields[1]))
        raise ValueError("No IPv4 resolver configured.")
    finally:
        conn.close()


def measure(dns, dev):
    result = {}
    for _ in range(2):
        try:
            result["resolver"] = vpn.resolve("whoami.akamai.net", dns, dev)
            break
        except Exception:
            continue
    if dev is None:
        try:
            result["ip"] = vpn.parse_report(vpn.read_json("api.ipify.org", "/?format=json", dns, 1280, None))["ip"]
        except Exception:
            pass
    return result


def trace_dns(link, slot, upstream, command):
    # A separate observational chain, no packet verdict or route changes.
    # Match the app-side veth, actual egress interface and translated resolver.
    table = "wl_probe_" + secrets.token_hex(6)
    rule = (f'add table inet {table}\n'
            f'add chain inet {table} watch {{ type filter hook forward priority 10; policy accept; }}\n'
            f'add rule inet {table} watch iifname "{link.dev}" oifname "wlwg{slot}" '
            f'ip daddr {ipaddress.IPv4Address(upstream)} udp dport 53 counter\n')
    net.run(["nft", "-f", "-"], rule)
    try:
        result = json.loads(subprocess.run(command, check=True, text=True, capture_output=True, timeout=22).stdout)
        rules = json.loads(net.run(["nft", "-j", "list", "chain", "inet", table, "watch"]))
        result["forwarded"] = any(expr.get("counter", {}).get("packets", 0) > 0
                                  for row in rules["nftables"] for expr in row.get("rule", {}).get("expr", []))
        return result
    finally:
        net.run(["nft", "delete", "table", "inet", table], optional=True)


def check(ctl, name):
    if not gate.acquire(blocking=False):
        raise ValueError("Verification busy. Try again in a moment.")
    try:
        revision = ctl.tunnel_revision
        app = next((a for a in ctl.state["apps"] if a["name"] == name), None)
        if not app or app["route"] != "VPN" or not ctl.state["docker"]:
            raise ValueError("Connect this application to a VPN first.")
        slot = app["active"]
        panel = next(t for t in ctl.state["tunnels"] if t["id"] == slot)
        expected = (panel.get("exit") or {}).get("ip")
        sandbox = net.namespace(app)
        link = net.Link(sandbox)
        if not link.owned() or not link.route_ok():
            raise ValueError("Guard or VPN route missing. Probe cancelled.")
        dns = resolver(app["id"])
        command = net.ns(sandbox) + [sys.executable, __file__, dns]
        result = trace_dns(link, slot, panel["profile"]["dns"], command)
        reference = measure(panel["profile"]["dns"], "wlwg" + slot)
        current = next((a for a in ctl.state["apps"] if a["name"] == name), {})
        if (revision != ctl.tunnel_revision or current.get("active") != slot or current.get("route") != "VPN"
                or net.namespace(app) != sandbox or not link.owned() or not link.route_ok()):
            raise ValueError("Route changed during the check. Please try again.")
        return dict(result, expected=expected, reference=reference.get("resolver"), dns=dns,
                    upstream=panel["profile"]["dns"], time=int(time.time()))
    except ValueError as e:
        if type(e) is ValueError and str(e).startswith(("Connect ", "Guard ", "Route ")):
            raise
        raise ValueError("Could not check the app resolver.") from None
    except Exception:
        raise ValueError("Unable to verify this container. Check its route and DNS.") from None
    finally:
        gate.release()


if __name__ == "__main__":
    print(json.dumps(measure(sys.argv[1], None)))
