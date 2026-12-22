import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

import connections
from controller import Controller
from server import create
from vpn_exit import ExitMonitor, parse_report

APP = dict(name="web", state="running", id="abcd", mode="bridge",
           stats={"listening":{"tcp":[443]}})
SAMPLE = """tcp 0 0 198.18.0.2:443 8.8.8.8:34327 cubic rtt:23.53/3 bytes_sent:2132 bytes_received:980
udp 0 0 [::ffff:172.17.0.2]:321 [::ffff:192.168.1.2]:53
tcp 0 0 [2606:4700::1]:234 [2001:4860:4860::8888]:443
tcp 0 0 127.0.0.1:321 127.0.0.1:80
udp 0 0 0.0.0.0:123 *:*
bad
DONE"""


class ConnectionTests(unittest.TestCase):
    def test_decode(self):
        a,b,c = list(connections.sockets(SAMPLE,APP))
        self.assertTrue(a["listening"] and a["public"])
        self.assertEqual((a["tx"],a["rx"],a["latency"]),(2132,980,23.53))
        self.assertEqual(b["peer"],"192.168.1.2")
        self.assertFalse(b["public"])
        self.assertIsNone(b["tx"])
        self.assertEqual(c["peer"],"2001:4860:4860::8888")

    def test_rate_and_scope(self):
        m=connections.Monitor()
        m.db=None
        state=dict(docker=True,apps=[APP,dict(APP,reason="Unsupported"),dict(APP,state="exited")])
        with patch("connections.time.monotonic",return_value=20) as tick, patch("connections.sample",return_value=SAMPLE) as fetch:
            first=m.read(state)
            self.assertIs(m.read(state),first)
            fetch.assert_called_once()
            self.assertNotIn("down",first["rows"][0])
            tick.return_value=23
            fetch.return_value=SAMPLE.replace("980","3980")
            self.assertEqual(m.read(state)["rows"][0]["down"],1000)
            tick.return_value=42
            m.expire()
            self.assertIsNone(m.cached)
            self.assertFalse(m.previous)
            m.expiry.cancel()

    def test_no_external_location_requests(self):
        m=connections.Monitor()
        m.db=Mock()
        m.db.get.return_value={"country":{"iso_code":"GB","names":{"en":"United Kingdom"}},
           "location":{"latitude":51.5,"longitude":0.0},"city":{"names":{"en":"London"}}}
        self.assertIsNone(m.locate("192.168.1.1"))
        m.db.get.assert_not_called()
        t=dict(exit={"ip":"8.8.8.8","code":""})
        self.assertEqual(m.enrich(dict(tunnels=[t]))["tunnels"][0]["exit"]["code"],"GB")
        self.assertFalse(t["exit"]["code"])

    def test_truncated_or_failed(self):
        m=connections.Monitor()
        with patch("connections.sample",side_effect=["ERROR",SAMPLE[:-4]]):
            report=m.read(dict(docker=True,apps=[APP,dict(APP,id="2")]))
        self.assertEqual(report["missing"],["abcd"])
        self.assertTrue(report["limited"])
        m.expiry.cancel()

    def test_private_api(self):
        with tempfile.TemporaryDirectory() as d:
            c=Controller(Path(d))
            client=create(c,"a"*32).test_client()
            def post(op,**body):
                return client.post("/api/"+op,base_url="https://localhost",json=body,headers={"X-Wayline":"1"})
            self.assertEqual(post("connections").status_code,401)
            self.assertEqual(post("login",token="a"*32).status_code,200)
            self.assertEqual(post("connections").status_code,400)
            c.state.update(docker=True,apps=[APP])
            with patch("connections.sample",return_value=SAMPLE):
                self.assertEqual(len(post("connections").json["rows"]),3)
            self.assertNotIn("8.8.8.8",str(c.state))

    def test_last_verified_is_never_a_current_ip(self):
        m=ExitMonitor()
        with patch("vpn_exit.lookup",return_value=parse_report({"ip":"1.1.1.1"})):
            m._worker(m.generation,"1.1.1.1",1380)
        with patch("vpn_exit.lookup",side_effect=TimeoutError):
            m._worker(m.generation,"1.1.1.1",1380)
        info=m.sample({})
        self.assertNotIn("ip",info)
        self.assertEqual(info["previous"]["ip"],"1.1.1.1")
        m.reset()
        self.assertIsNone(m.previous)
