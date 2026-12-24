import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import dns.message
import dns.rrset

from controller import Controller
from peer_names import reverse, route_for
from server import create


class PeerTests(unittest.TestCase):
    def setUp(self):
        self.app = dict(id="app", name="demo", state="running", route="VPN", active="2", selected=True)
        self.tunnel = dict(id="2", status="Connected", profile={"dns": "10.0.0.53"})
        self.route = ("2", "wlwg2", "10.0.0.53")

    def test_no_fallback(self):
        self.assertEqual(route_for(self.app, {"2": self.tunnel}), self.route)
        self.assertIsNone(route_for(self.app, {}))
        self.assertIsNone(route_for(self.app, {"2": dict(self.tunnel, status="Paused")}))
        self.assertIsNone(route_for(dict(self.app, route="Fallback"), {}))
        with patch("peer_names.tunnel_socket", side_effect=OSError), patch("dns.resolver.Resolver") as direct:
            with self.assertRaises(OSError):
                reverse("1.1.1.1", self.route)
            direct.assert_not_called()

    def test_bound_ptr(self):
        def answer(q, resolver, **kwargs):
            self.assertEqual(resolver, "10.0.0.53")
            response = dns.message.make_response(q)
            response.answer.append(dns.rrset.from_text("1.1.1.1.in-addr.arpa.", 120, "IN", "PTR", "One.example."))
            return dns.message.from_wire(response.to_wire())
        with patch("peer_names.tunnel_socket") as sock, patch("dns.query.udp", side_effect=answer):
            self.assertEqual(reverse("1.1.1.1", self.route), ("one.example", 120))
            self.assertEqual(sock.call_args.args[-1], "wlwg2")

    def test_direct_ipv6(self):
        route = route_for(dict(self.app, route="Direct", selected=False), {})
        with patch("dns.resolver.Resolver") as resolver:
            resolver.return_value.resolve.return_value.rrset = dns.rrset.from_text(
                "example.", 3600, "IN", "PTR", "Edge.example.")
            self.assertEqual(reverse("2606:4700:4700::1111", route), ("edge.example", 900))

    def test_api_scope_and_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "peer-domains.json").write_text(
                '[{"app":"demo","port":443,"host":"download.example"},'
                '{"app":"demo","port":443,"host":"unrelated.example"}]')
            ctl = Controller(Path(tmp))
            client = create(ctl, "a"*32).test_client()
            def post(op, **body):
                return client.post("/api/"+op, base_url="https://localhost",
                                   json=body, headers={"X-Wayline": "1"})
            self.assertEqual(post("peer-names").status_code, 401)
            self.assertEqual(post("map-host").status_code, 401)
            self.assertEqual(post("login", token="a"*32).status_code, 200)
            self.assertEqual(post("map-host").json, {})
            self.assertEqual(post("peer-names", peers=["1.1.1.1"]*13, via="2").status_code, 400)
            ctl.state.update(docker=True, apps=[self.app], tunnels=[self.tunnel])
            rows = "tcp 0 0 10.0.0.1:321 1.1.1.1:443\ntcp 0 0 10.0.0.1:322 10.0.0.3:443\nDONE"
            with patch("connections.sample", return_value=rows):
                self.assertEqual(len(post("connections").json["rows"]), 2)
            def lookup(via):
                return post("peer-names", peers=["1.1.1.1", "10.0.0.3", "8.8.8.8"], via=via).json["names"]
            def forward(host, route, kind):
                return ({"1.1.1.1"} if host == "download.example" else {"9.9.9.9"}), 60
            with patch("peer_names.reverse", return_value=("edge.example", 60)) as resolve, \
                    patch("peer_names.forward", side_effect=forward):
                self.assertEqual(lookup("direct"), {})
                self.assertEqual(lookup("2"), {"1.1.1.1": None})
                for _ in range(50):
                    if lookup("2").get("1.1.1.1"):
                        break
                    time.sleep(.01)
                self.assertEqual(lookup("2"), {"1.1.1.1": {
                    "ptr": "edge.example", "matches": {"app:443": ["download.example"]}}})
                resolve.assert_called_once_with("1.1.1.1", self.route)
                self.tunnel["status"] = "Paused"
                self.assertEqual(lookup("2"), {})
