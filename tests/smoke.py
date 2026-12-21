"""Run on a Linux Docker host. No provider, real apps or public IP service needed."""
import json
import os
import secrets
import subprocess as sp
import sys
import time
import socket

image = sys.argv[1] if len(sys.argv) > 1 else "wayline:local"
prefix = "wltest-" + secrets.token_hex(4)
started = []


def docker(*args, data=None, check=True):
    result = sp.run(["docker", *args], input=data, capture_output=True, text=True, timeout=75)
    if check and result.returncode:
        raise RuntimeError(result.stderr[:600])
    return result.stdout.strip()


def inside(name, *cmd, **kwargs):
    return docker("exec", "-i", prefix + name, *cmd, **kwargs)


def start(name, *args, command=("sleep", "900")):
    container = prefix + name
    docker("run", "-d", "--network", prefix, "--name", container, *args, image, *command)
    started.append(container)


def probe(name, ip):
    return inside(name, "python", "-c",
                  f"import socket; s=socket.create_connection(('{ip}', 8123),1); print('yes')",
                  check=False) == "yes"


def expect(cond, label):
    if not cond:
        raise AssertionError(label)
    print("PASS", label, flush=True)


def main():
    docker("network", "create", prefix)
    try:
        start("peer", "--cap-add", "NET_ADMIN")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        start("a", "-p", f"127.0.0.1:{port}:8123", command=("python", "-m", "http.server", "8123"))
        # Start b after gateway startup to verify mount propagation.
        start("control")
        docker("run", "-d", "--network", "none", "--name", prefix+"strict",
               image, "sleep", "900")
        started.append(prefix+"strict")
        expect(not inside("strict", "ip", "route"), "strict startup before controller has no route")
        start("gateway", "--cap-add", "NET_ADMIN", "--cap-add", "SYS_ADMIN",
              "--sysctl", "net.ipv4.ip_forward=1", "--security-opt", "no-new-privileges:true", "--label", "io.wayline.gateway=true",
              "-v", "/var/run/docker.sock:/var/run/docker.sock:ro",
              "-v", "/var/run/docker/netns:/run/netns:ro,rslave", "--tmpfs", "/data:mode=0700",
              command=("python", "server.py"))
        ip = docker("inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}", prefix + "peer")
        pk = inside("peer", "wg", "genkey")
        client = inside("gateway", "wg", "genkey")
        peer_public = inside("peer", "wg", "pubkey", data=pk + "\n")
        local_public = inside("gateway", "wg", "pubkey", data=client + "\n")
        inside("peer", "ip", "link", "add", "wgpeer", "type", "wireguard")
        inside("peer", "wg", "set", "wgpeer", "private-key", "/dev/stdin", "listen-port", "51820",
               "peer", local_public, "allowed-ips", "192.0.2.2/32", data=pk + "\n")
        inside("peer", "sh", "-ec", """
ip addr add 192.0.2.1/24 dev wgpeer
ip link set wgpeer up
# The peer also owns the bridge IP. Make that address reachable only directly.
nft 'add table inet lab'
nft 'add chain inet lab input { type filter hook input priority 0; }'
nft 'add rule inet lab input iifname "wgpeer" ip daddr != 192.0.2.1 drop'
dnsmasq --no-resolv --no-hosts --address=/probe.test/192.0.2.1 --pid-file=/tmp/dns.pid
""")
        docker("exec", "-d", prefix + "peer", "python", "-m", "http.server", "8123")
        conf = f"""[Interface]
PrivateKey = {client}
Address = 192.0.2.2/32
DNS = 192.0.2.1
[Peer]
PublicKey = {peer_public}
AllowedIPs = 0.0.0.0/0
Endpoint = {ip}:51820
"""
        time.sleep(3)
        start("b")
        time.sleep(5)
        expect(probe("a", ip) and not probe("a", "192.0.2.1"), "direct baseline")
        inside("gateway", "python", "-c", """
import json,ssl,urllib.request as u,http.cookiejar as cj,pathlib,sys
c=u.build_opener(u.HTTPSHandler(context=ssl._create_unverified_context()),u.HTTPCookieProcessor(cj.CookieJar()))
def call(op,body=None):
    req=u.Request('https://localhost:8787/api/'+op,json.dumps(body).encode() if body else None,{'Content-Type':'application/json','X-Wayline':'1'})
    return json.load(c.open(req,timeout=20))
call('login',dict(token=pathlib.Path('/data/admin-token').read_text().strip()))
call('profile',dict(name='Lab',config=sys.stdin.read()))
call('routes',dict(names=[sys.argv[1]+'a',sys.argv[1]+'b'],enabled=True,guard=True))
""", prefix, data=conf)
        time.sleep(5)
        for name in ("a", "b"):
            expect(probe(name, "192.0.2.1"), name + " reaches tunnel-only address")
            expect(probe(name, "probe.test"), name + " uses tunnel DNS")
            expect(not probe(name, ip), name + " cannot connect directly")
        expect(probe("control", ip) and not probe("control", "192.0.2.1"), "control remains direct")
        webip = docker("inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}", prefix+"a")

        time.sleep(1)
        expect(probe("control", webip), "inbound Docker service still accepts connections")
        def request(op, body):
            return json.loads(inside("gateway","python","-c", """
import urllib.request as u, ssl,sys,json,http.cookiejar as cj,pathlib
client=u.build_opener(u.HTTPSHandler(context=ssl._create_unverified_context()),u.HTTPCookieProcessor(cj.CookieJar()))
def call(op,body):
    r=u.Request('https://localhost:8787/api/'+op,json.dumps(body).encode() if body else None,{'Content-Type':'application/json','X-Wayline':'1'})
    try:
        return json.load(client.open(r))
    except u.HTTPError as e:
        raise RuntimeError(e.read().decode()) from None
call("login",{"token":pathlib.Path("/data/admin-token").read_text().strip()})
result=call(sys.argv[1],json.load(sys.stdin))
if "apps" in result:
    result=[a for a in result["apps"] if a["name"].startswith(sys.argv[2])]
print(json.dumps(result))
""", op, prefix, data=json.dumps(body)))
        time.sleep(4)
        rows = request("state", None)
        expect(any(a["name"]==prefix+"b" and a["stats"]["tx"]>0 and a["stats"]["rx"]>0 for a in rows), "late discovery and traffic accounting")
        def lan():
            try:
                with socket.create_connection(("127.0.0.1",port),timeout=2) as web:
                    web.sendall(b"GET / HTTP/1.0\r\n\r\n")
                    return b"200 OK" in web.recv(256)
            except OSError:
                return False
        app = next(a for a in rows if a["name"] == prefix+"a")
        identity = dict(id=app["id"], name=app["name"])
        route = dict(names=[app["name"]], id=app["id"], enabled=True, guard=True, slot="0")
        expect(lan() and not probe("peer","192.0.2.2"), "published port open and VPN inbound closed by default")
        request("routes", dict(**route, twoWay=True))
        time.sleep(4)
        expect(probe("peer","192.0.2.2"), "inbound via selected VPN and symmetric replies")
        docker("exec", "-d", prefix+"a", "python", "-c",
               "import socket;s=socket.socket(2,2);s.bind(('0.0.0.0',17171));data,addr=s.recvfrom(32);s.sendto(data,addr)")
        time.sleep(.5)
        udp = inside("peer","python","-c","import socket;s=socket.socket(2,2);s.settimeout(3);s.sendto(b'echo',('192.0.2.2',17171));print(s.recv(32).decode())",check=False)
        expect(udp=="echo","inbound UDP on an unpublished port")
        request("routes", dict(**route, twoWay=False))
        time.sleep(2)
        expect(not probe("peer","192.0.2.2"), "disabling inbound closes the VPN port")
        request("startup", dict(**identity, enabled=True))
        time.sleep(5)
        expect(lan(), "strict mode preserves LAN port")
        expect(not probe("a",ip) and probe("a","probe.test"), "strict toggle routes outbound and DNS")
        request("power",dict(on=False))
        time.sleep(4)
        expect(lan() and not probe("a",ip), "strict mode keeps LAN with VPN paused")
        docker("restart","-t","1",prefix+"a")
        time.sleep(4)
        expect(lan() and not inside("a","ip","route","list","default"), "strict reboot has no default route and retains LAN")
        request("power",dict(on=True))
        time.sleep(6)
        expect(lan() and probe("a","192.0.2.1") and not probe("a",ip), "strict app reconnects to VPN")
        request("startup", dict(**identity, enabled=False))
        time.sleep(5)
        expect(lan() and probe("a","192.0.2.1") and not probe("a",ip), "toggle off restores Docker port and keeps Guard")
        expect(docker("inspect","-f","{{.Id}}",prefix+"a")==app["id"], "app identity preserved")
        if os.getenv("WL_FOCUSED"):
            return
        request("routes", dict(names=[prefix+"b"],enabled=True,guard=False))
        request("power",dict(on=False))
        time.sleep(4)
        expect(not probe("a",ip) and probe("b",ip),"paused tunnel · guard blocks, unguarded app falls back")
        request("power",dict(on=True))
        time.sleep(6)
        expect(probe("a","192.0.2.1") and probe("b","192.0.2.1"),"resume returns both apps to VPN")
        request("routes",dict(names=[prefix+"b"],enabled=False,guard=False))
        time.sleep(3)
        expect(probe("b",ip) and not probe("b","192.0.2.1"),"deselect restores normal networking")
        request("routes",dict(names=[prefix+"b"],enabled=True,guard=True))
        time.sleep(4)
        docker("restart", prefix+"b")
        time.sleep(6)
        expect(probe("b","192.0.2.1") and not probe("b",ip), "route reapplied after app restart")
        # A separate peer on a second subnet with an independent client key.
        start("second", "--cap-add", "NET_ADMIN")
        addr = docker("inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}", prefix+"second")
        sk = inside("second", "wg", "genkey")
        ck = inside("gateway", "wg", "genkey")
        spub = inside("second", "wg", "pubkey", data=sk + "\n")
        cpub = inside("gateway", "wg", "pubkey", data=ck + "\n")
        inside("second", "ip", "link", "add", "wgpeer", "type", "wireguard")
        inside("second", "wg", "set", "wgpeer", "private-key", "/dev/stdin", "listen-port", "51820",
               "peer", cpub, "allowed-ips", "192.0.3.2/32", data=sk + "\n")
        inside("second", "sh", "-ec", """
ip addr add 192.0.3.1/24 dev wgpeer
ip link set wgpeer up
dnsmasq --no-resolv --no-hosts --address=/probe.test/192.0.3.1 --pid-file=/tmp/dns.pid
""")
        docker("exec", "-d", prefix+"second", "python", "-m", "http.server", "8123")
        other = conf.replace(client, ck).replace(peer_public, spub).replace("192.0.2.", "192.0.3.").replace(ip+":51820", addr+":51820")
        request("profile", dict(slot="new", name="Second", config=other))
        request("routes", dict(names=[prefix+"strict"], enabled=True, guard=True, slot="1"))
        request("routes", dict(names=[prefix+"b"], enabled=True, guard=True, slot="0", backup="1"))
        time.sleep(7)
        expect(probe("strict","192.0.3.1") and probe("strict","probe.test") and not probe("strict",ip),
               "strict app and DNS use second VPN only")
        expect(probe("b","192.0.2.1") and not probe("b","192.0.3.1"), "simultaneous primary route")
        inside("peer", "ip", "link", "set", "wgpeer", "down")
        inside("gateway", "ip", "link", "del", "wlwg0")
        time.sleep(8)
        expect(probe("b","192.0.3.1") and not probe("a","192.0.3.1") and not probe("b",ip),
               "only opted-in app fails over")
        inside("peer", "ip", "link", "set", "wgpeer", "up")
        for _ in range(12):
            if probe("b", "192.0.2.1"):
                break
            time.sleep(3)
        expect(probe("b","192.0.2.1"), "automatic return to primary")
        request("startup", dict(**identity, enabled=True))
        request("routes", dict(**route, twoWay=True))
        time.sleep(5)
        expect(probe("peer","192.0.2.2") and lan(), "simultaneous two-way VPN and strict LAN access")
        inside("gateway", "ip", "link", "del", "wlwg0")
        expect(not probe("a", ip) and not probe("b", ip), "no direct route after WireGuard loss")
        docker("stop", "-t", "2", prefix + "gateway")
        expect(not probe("a", ip) and not probe("b", ip), "guard survives gateway shutdown")
        expect(probe("control", ip), "control still direct after shutdown")
        docker("restart","-t","1",prefix+"a")
        time.sleep(2)
        expect(lan() and not probe("a",ip) and not inside("a","ip","route","list","default"),
               "toggle-protected restart has LAN only while Wayline is offline")
        docker("restart", prefix+"strict")
        expect(not inside("strict", "ip", "route") and not probe("strict",ip),
               "strict restart isolated while gateway offline")
    except Exception:
        if prefix + "gateway" in started:
            sandbox = docker("inspect", "-f", "{{.NetworkSettings.SandboxKey}}", prefix + "a").split("/")[-1]
            for ns in ([], ["nsenter", "--net=/run/netns/" + sandbox, "--"]):
                print(inside("gateway", *ns, "sh", "-c", "ip -br addr; ip rule; ip route show table all | grep -v local; ip -s link | grep -A5 -E 'wl(v|tun|wg)'; nft list tables; cat /proc/sys/net/ipv4/conf/*/rp_filter; wg show; ip route get 192.0.2.1 mark 0x574c; nft list table inet wl_guard || nft list table inet wl_gateway",check=False))
            print(docker("logs", "--tail", "12", prefix + "gateway", check=False))
        raise
    finally:
        if prefix+"gateway" in started:
            docker("rm", "-f", prefix+"gateway", check=False)
            started.remove(prefix+"gateway")
        owner = docker("inspect","-f","{{.Id}}",prefix+"a",check=False)
        isolated = []
        if owner:
            label = "label=io.wayline.isolation="+owner
            for relay in docker("ps","-aq","--filter",label).split():
                docker("rm","-f",relay,check=False)
            isolated = docker("network","ls","-q","--filter",label).split()
        for name in reversed(started):
            docker("rm", "-f", name, check=False)
        for name in [*isolated, prefix]:
            docker("network", "rm", name, check=False)


if __name__ == "__main__":
    main()
