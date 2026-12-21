import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import network
from history import History
from test_app import CONFIG, PEER
import base64

OTHER = base64.b64encode(bytes(range(64,96))).decode()
from controller import Controller
from tunnels import choose


class Release(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_history_persistence_restart_and_rollover(self):
        h = History(self.folder)
        def row(rx, tx, sandbox="aaa"):
            return dict(name="sample", sandbox=sandbox, stats={"devices": {"eth0": [rx, tx]}})
        t = 1728000000
        h.record([row(100, 300)], t)
        h.record([row(120, 310)], t+31)
        h = History(self.folder)
        h.record([row(130, 390)], t+65)
        h.record([row(5, 2, "bbb")], t+86400)
        self.assertEqual(h.series("day", "", t+86400)[-1]["rx"], 5)
        self.assertEqual(h.series("week", "sample", t+86400)[-2]["tx"], 90)
        self.assertEqual(sum(r["rx"] for r in h.series("month", "", t+86400)), 35)
        self.assertFalse(any(r["tx"] for r in h.series("month", "other", t+86400)))

    def test_bindings_persist_without_exposing_keys(self):
        c = Controller(self.folder)
        c.change("profile", dict(slot="new", name="A", config=CONFIG))
        c.change("profile", dict(slot="new", name="B", config=CONFIG.replace(PEER, OTHER)))
        c.state["apps"] = [dict(name="client", strict=True, reason="")]
        args = dict(names=["client"], enabled=True, guard=True, slot="1", backup="0")
        c.change("routes", args)
        self.assertEqual(Controller(self.folder).config["bindings"]["client"], ["1", "0"])
        self.assertNotIn(OTHER, str(c.state))
        for bad in [dict(backup="1"), dict(guard=False), dict(slot="99")]:
            with self.assertRaises(ValueError):
                c.change("routes", {**args, **bad})
        with self.assertRaises(ValueError):
            c.change("remove", {"slot": "1"})

    def test_failover(self):
        for status, expected in [("Connected","0"), ("Stale","1"), ("Error","1"), ("Paused","0")]:
            reports = {"0": {"status": status}, "1": {"status": "Connected"}}
            self.assertEqual(choose("0", "1", reports), expected)
            self.assertEqual(choose("0", "", reports), "0")
            reports["1"]["status"] = "Paused"
            self.assertEqual(choose("0", "1", reports), "0")

    def test_provider_policy_template(self):
        from profile_wg import parse, wire, public
        rules = ("PostUp = ip -4 rule add from 10.0.0.2 table 300 prio 1; "
                 "ip -4 route add default via 10.0.0.1 dev pi0 table 300; "
                 "ip -6 rule add from fd00::2 table 301 prio 1; "
                 "ip -6 route add default via fd00::1 dev pi0 table 301;\n"
                 "PostDown = ip -4 rule del from 10.0.0.2 table 300 prio 1; "
                 "ip -6 rule del from fd00::2 table 301 prio 1;\n")
        example = CONFIG.replace("[Peer]", rules + "[Peer]")
        parsed = parse(example, "Provider")
        self.assertTrue(public(parsed)["managedRoutes"])
        self.assertNotIn("pi0", str(parsed))
        self.assertNotIn("PostUp", wire(parsed))
        for field in ["PostUp = echo test", "PreUp = echo test", "PostDown = ip link del eth0"]:
            with self.assertRaises(ValueError):
                parse(example.replace("[Peer]", field + "\n[Peer]"), "Provider")
        with self.assertRaises(ValueError):
            parse(example.replace("dev pi0", "dev pi0; echo test"), "Provider")

    def test_icon_fallback(self):
        rows = [dict(Names=["/"+str(i)], Id=str(i), Image="app", Labels={"icon": url},
                     HostConfig={"NetworkMode":"none"}, State="running", NetworkSettings={"Networks":{}})
                for i, url in enumerate(["https://example.org/icon.png", "javascript:bad", "", "http://bad"])]
        with patch("network.docker", side_effect=[[], rows]):
            result = network.inventory()
        self.assertEqual([r["icon"] for r in result], ["https://example.org/icon.png","","",""])
        self.assertTrue(all(r["strict"] for r in result))
