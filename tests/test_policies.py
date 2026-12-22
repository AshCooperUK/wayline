import copy
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

from controller import Controller
from policies import bindings, public_rules, BLOCKED
from test_app import CONFIG, PEER
from test_release import OTHER


class Policies(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.c = Controller(self.folder)
        self.c.change("profile", dict(name="One", config=CONFIG))
        self.c.change("profile", dict(slot="new", name="Two", config=CONFIG.replace(PEER, OTHER)))
        self.c.state["apps"] = [dict(id=n*64, name=n, reason="", mode="bridge", route="VPN")
                               for n in ("a", "b")]
        self.c.change("routes", dict(names=["a", "b"], slot="0", enabled=True, guard=True))
        self.enterContext(patch("network.down"))
        self.rule = dict(proto="tcp", port=80, target=8080, name="a", id="a"*64)

    def change(self, op="ports", slot="0", **data):
        self.c.change(op, dict(slot=slot, revision=self.c.instance+"-"+str(self.c.tunnel_revision), **data))

    def test_backups_and_default(self):
        self.c.change("routes", dict(names=["a"], slot="1", enabled=True, guard=True, backup="0"))
        self.change("remove", confirm=True, default="1", action="move", destination="1")
        saved=Controller(self.folder).config
        self.assertEqual(saved["default"], "1")
        for name in ("a","b"):
            self.assertEqual(bindings(saved,name),["1",""])
        self.c.change("profile", dict(slot="new", name="Added", config=CONFIG))
        self.assertEqual(self.c.config["default"], "1")
        self.assertEqual(self.c.config["profile"]["name"], "Added")
        self.c.change("routes", dict(names=["b"], enabled=True, guard=True))
        self.assertEqual(bindings(self.c.config,"b"),["1",""])

    def test_block_survives_reimport(self):
        self.change(rules=[self.rule])
        self.change("remove", confirm=True, default="1", action="block")
        self.change("remove", slot="1", confirm=True, action="block")
        self.assertFalse(self.c.config["profile"])
        self.assertEqual(self.c.config["ports"],{})
        self.c.change("profile",dict(slot="new",name="Fresh",config=CONFIG))
        self.assertEqual(Controller(self.folder).config["bindings"]["a"], [BLOCKED,""])
        with self.assertRaises(ValueError):
            self.c.change("routes",dict(names=["a"], enabled=True, guard=False))

    def test_direct_acknowledgement(self):
        original=copy.deepcopy(self.c.config)
        with self.assertRaises(ValueError):
            self.change("remove",confirm=True,default="1",action="direct")
        self.assertEqual(self.c.config,original)
        self.change("remove",confirm=True,default="1",action="direct",allowDirect=True)
        self.assertFalse(self.c.config["apps"])
        self.assertCountEqual(self.c.config["cleanup"],["a","b"])

    def test_stale_edits_rejected(self):
        for op in ("remove","ports"):
            with self.assertRaises(ValueError):
                self.c.change(op,dict(slot="0",revision="old",confirm=True,action="block",default="1",rules=[]))

    def test_exclusivity_and_protocol(self):
        b=dict(self.rule,name="b",id="b"*64)
        for bad in (b,dict(b,proto="all"),dict(b,proto="sctp"),dict(b,port=0),
                    dict(b,port=65536),dict(b,port=81,source="bad"),dict(b,port=81,id="stale")):
            with self.assertRaises(ValueError):
                self.change(rules=[self.rule,bad])
        self.change(rules=[self.rule,dict(b,proto="udp"),dict(b,port=81,source="192.0.2.7")])
        self.assertEqual(public_rules(self.c.config,"0")[-1]["source"],"192.0.2.7/32")
        self.c.change("routes",dict(names=["a"],slot="1",enabled=True,guard=True))
        self.assertEqual(len(public_rules(self.c.config,"0")),2)
        self.change(rules=[dict(b,proto="all")])
        self.assertEqual(self.c.config["ports"],{})
        self.assertEqual(self.c.config["inbound"]["0"]["name"],"b")
        self.change(rules=[])
        self.assertEqual(self.c.config["inbound"],{})

    def test_unrelated_rules_retained(self):
        self.c.change("routes",dict(names=["a"],slot="1",enabled=True,guard=True))
        self.change(slot="1",rules=[self.rule])
        self.change("remove",confirm=True,default="1",action="move",destination="1")
        self.assertEqual(len(public_rules(self.c.config,"1")),1)
        self.assertEqual(public_rules(self.c.config,"1")[0]["id"],"a"*64)

    def test_guard_and_primary_required(self):
        with self.assertRaises(ValueError):
            self.change(slot="1",rules=[self.rule])
        self.c.change("routes",dict(names=["a"],slot="0",enabled=True,guard=False))
        with self.assertRaises(ValueError):
            self.change(rules=[self.rule])
