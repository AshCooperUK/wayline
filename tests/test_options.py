import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import network
from controller import Controller
from lan_relay import local
from test_app import CONFIG


class Policy(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.c = Controller(self.folder)
        self.c.change("profile", dict(name="Lab", config=CONFIG))
        self.c.state["apps"] = [dict(id=name*64, name=name, reason="", mode="bridge", route="VPN")
                                for name in ("a", "b")]

    def assign(self, name, **changes):
        body = dict(names=[name], id=name*64, enabled=True, guard=True, slot="0", twoWay=True)
        self.c.change("routes", {**body, **changes})

    def test_exclusive_inbound(self):
        self.assign("a")
        with self.assertRaises(ValueError):
            self.assign("b")
        self.assertEqual(Controller(self.folder).config["inbound"]["0"]["name"], "a")
        self.assign("a", twoWay=False)
        self.assign("b")
        self.c.change("profile", dict(name="Replacement", config=CONFIG))
        self.assertFalse(self.c.config["inbound"])

    def test_wrong_target_or_unprotected(self):
        for data in (dict(guard=False), dict(id="wrong"), dict(names=["a","b"])):
            with self.assertRaises(ValueError):
                self.assign("a", **data)
        self.assertFalse(self.c.config["inbound"])

    def test_strict_requires_guard_and_matching_id(self):
        body = dict(name="a", enabled=True, id="a"*64)
        with self.assertRaises(ValueError):
            self.c.change("startup", body)
        self.assign("a", twoWay=False)
        with self.assertRaises(ValueError):
            self.c.change("startup", {**body, "id":"old"})

    def test_rollback(self):
        self.assign("a", twoWay=False)
        plan = dict(id="a"*64, ports={}, network="test")
        with patch("isolation.plan", return_value=plan), patch("isolation.restore") as restore, \
             patch("isolation.enable", side_effect=network.Failure("Unavailable")):
            with self.assertRaises(ValueError):
                self.c.change("startup", dict(name="a",enabled=True,id="a"*64))
            restore.assert_called_once_with(plan)
        self.assertEqual(Controller(self.folder).config["isolation"], {})
        self.assertTrue(self.c.config["apps"]["a"])

    def test_relay_source_ranges(self):
        self.assertTrue(local("192.168.2.3"))
        self.assertTrue(local("10.0.0.9"))
        self.assertFalse(local("8.8.8.8"))

    def test_qualified_forwarding(self):
        with patch("network.run") as run:
            network.forwarding([("wlwg2", "wlv123456789ab", "10.2.0.4", "198.18.0.6")])
            rules = run.call_args.args[1]
            self.assertIn('iifname "wlwg2" ip daddr 10.2.0.4', rules)
            self.assertIn('oifname "wlv123456789ab" ip daddr 198.18.0.6', rules)
            self.assertIn("ct status dnat", rules)
            network.forwarding([])
            self.assertNotIn("dnat ip to", run.call_args.args[1])
