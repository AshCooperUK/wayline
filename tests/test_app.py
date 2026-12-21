import base64
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from controller import Controller
from profile_wg import parse, public, wire
from server import create

PRIVATE = base64.b64encode(bytes(range(32))).decode()
PEER = base64.b64encode(bytes(range(32,64))).decode()
CONFIG = f"""[Interface]
PrivateKey = {PRIVATE}
Address = 10.0.0.2/32, fd00::2/128
DNS = 10.0.0.53, 1.1.1.1
[Peer]
PublicKey = {PEER}
AllowedIPs = ::/0, 0.0.0.0/0
Endpoint = vpn.example.net:51820
"""


class Profiles(TestCase):
    def test_full(self):
        profile = parse(CONFIG, "Node")
        self.assertEqual(profile["address"], "10.0.0.2")
        self.assertEqual(profile["dns"], "10.0.0.53")
        self.assertNotIn(PRIVATE, str(public(profile)))
        self.assertNotIn(PEER, str(public(profile)))
        self.assertIn("AllowedIPs = 0.0.0.0/0", wire(profile))
        self.assertNotIn("::", wire(profile))

    def test_invalid(self):
        for bad in [CONFIG + "PostUp = echo hi", CONFIG + "[Peer]", CONFIG.replace(PRIVATE, "x"),
                    CONFIG.replace("0.0.0.0/0", "10.0.0.0/8"), CONFIG.replace("51820", "0"),
                    CONFIG.replace("vpn.example.net", "host; other"), CONFIG.replace("10.0.0.53", "127.0.0.11")]:
            with self.assertRaises(ValueError):
                parse(bad, "Node")


class Api(TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.folder = Path(d.name)
        self.ctl = Controller(self.folder)
        self.client = create(self.ctl, "a"*32).test_client()
        self.base = "https://localhost"

    def post(self, op, **kwargs):
        return self.client.post("/api/"+op, base_url=self.base, json=kwargs, headers={"X-Wayline":"1"})

    def test_auth(self):
        self.assertEqual(self.client.get("/api/state").status_code, 401)
        self.assertEqual(self.post("login", token="wrong").status_code, 401)
        self.assertEqual(self.post("login", token="a"*32).status_code, 200)
        self.assertEqual(self.client.post("/api/power",base_url=self.base,json={"on":False}).status_code,403)
        self.assertEqual(self.client.get("/api/state", base_url=self.base).status_code, 200)
        self.assertEqual(self.post("logout").status_code, 200)
        self.assertEqual(self.client.get("/api/state", base_url=self.base).status_code, 401)

    def test_profile_persistence(self):
        self.post("login", token="a"*32)
        self.assertEqual(self.post("profile",name="Lab",config=CONFIG).status_code,200)
        self.assertEqual(self.post("profile",name="Bad",config="invalid").status_code,400)
        ctl = Controller(self.folder)
        self.assertEqual(ctl.config["profile"]["name"], "Lab")
        with patch("network.inventory",return_value=[]), patch.object(ctl,"tunnel",return_value="Connecting"):
            ctl.poll()
        self.assertNotIn(PRIVATE,str(ctl.state))

    def test_bulk_is_atomic(self):
        self.post("login", token="a"*32)
        self.post("profile",name="Lab",config=CONFIG)
        self.ctl.state["apps"] = [{"name":"one","reason":""},{"name":"two","reason":"host"}]
        self.assertEqual(self.post("routes",names=["one","two"],enabled=True,guard=True).status_code,400)
        self.assertEqual(self.ctl.config["apps"],{})
        self.assertEqual(self.post("routes",names=["one"],enabled=True,guard=True).status_code,200)
        self.assertEqual(self.ctl.config["apps"],{"one":True})
        self.assertEqual(self.post("routes",names=["one"],enabled=False,guard=False).status_code,200)
        self.assertEqual(self.ctl.config["cleanup"],["one"])

class Inventory(TestCase):
    def test_compose_labels(self):
        from network import inventory
        def item(name, labels):
            return dict(Names=["/"+name], Id=name, State="running", Image="sample:latest",
                        Labels=labels, HostConfig={"NetworkMode":"bridge"},
                        NetworkSettings={"Networks":{"bridge":{}}})
        rows = [item("custom-name", {"com.docker.compose.project":"sample",
                                   "com.docker.compose.service":"web", "other":"private"}),
                item("sample-worker-1", None)]
        with patch("network.docker", side_effect=[[dict(Driver="bridge",Name="bridge")], rows]):
            service, standalone = inventory()
        self.assertEqual((service["project"],service["service"]), ("sample","web"))
        self.assertNotIn("private", str(service))
        self.assertEqual((standalone["project"], standalone["service"]), ("",""))


class MultiPeer(TestCase):
    extra_key = base64.b64encode(bytes(range(64,96))).decode()
    extra = f"\n[Peer]\nAllowedIPs = 0.0.0.0/32\nPublicKey = {extra_key}\nEndpoint = alternate.example.net:51820\nPersistentKeepalive = 15\n"

    def test_default_last_and_first(self):
        interface, default = CONFIG.split("[Peer]")
        for raw in [CONFIG+self.extra, interface+self.extra+"[Peer]"+default]:
            parsed = parse(raw, "test")
            self.assertEqual(parsed["peer"],PEER)
            self.assertEqual(parsed["extra"][0]["keep"],15)
            self.assertEqual(wire(parsed).count("[Peer]"),2)
            self.assertIn("AllowedIPs = 0.0.0.0/32",wire(parsed))
            self.assertNotIn(self.extra_key,str(public(parsed)))

    def test_ambiguous_or_repeated(self):
        for bad in [CONFIG+self.extra.replace("/32","/0"),CONFIG+self.extra.replace(self.extra_key,PEER),
                    CONFIG+"\nEndpoint = repeated.example.net:4500"]:
            with self.assertRaises(ValueError):
                parse(bad, "test")

    def test_handshake_only_from_default(self):
        import network
        with patch("network.run", return_value=f"{PEER}\t0\n{self.extra_key}\t999"):
            self.assertEqual(network.handshake(PEER),0)


class TcpSizing(TestCase):
    def test_mss_cap_respects_tunnel(self):
        from network import firewall
        for mtu, expected in [(1280, 1240), (1380, 1280), (1500, 1280)]:
            rules = firewall("1.1.1.1", mtu)
            rule = next(line for line in rules.splitlines() if 'maxseg' in line)
            self.assertIn('oifname "wltun0"', rule)
            self.assertIn(f"size > {expected} tcp option maxseg size set {expected}", rule)
            self.assertIn("policy drop", rules)

