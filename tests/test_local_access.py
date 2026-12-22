import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import local_access as la
from controller import Controller

HOSTS = [dict(host="192.168.56.10", dev="eno1", network="192.168.56.0/24")]
APP = dict(name="web", id="a"*64, state="running", mode="bridge",
           stats={"listening":{"tcp":[8080], "udp":[]}})
ROW = dict(enabled=True, host="192.168.56.10", port=18081, target=8080, proto="tcp",
           sources=["192.168.56.15", "10.1.2.0/24"])


class LanAccess(unittest.TestCase):
    def test_sources(self):
        r = la.validate([ROW], APP, HOSTS, [], [])[0]
        self.assertEqual(r["sources"], ["10.1.2.0/24", "192.168.56.15/32"])
        for bad in ([], [None], ["::1"], ["127.0.0.1"], ["0.0.0.0/0"], ["10.0.0.0/7"],
                    ["192.168.0.3/24"], ["example.org"], ["1.1.1.1"]):
            with self.assertRaises(ValueError):
                la.validate([dict(ROW, sources=bad)], APP, HOSTS, [], [])

    def test_bindings_and_conflicts(self):
        for k, value in (("port", 0),("target", True),("port", 65536), ("enabled",1),
                         ("proto","both"),("host","0.0.0.0"),("host","192.168.56.14")):
            with self.assertRaises(ValueError):
                la.validate([{**ROW,k:value}], APP, HOSTS, [], [])
        with self.assertRaises(ValueError):
            la.validate([ROW,ROW], APP, HOSTS, [], [])
        with self.assertRaisesRegex(ValueError, "database"):
            la.validate([ROW], APP, HOSTS, [], [dict(ROW,host="0.0.0.0",name="database")])
        self.assertEqual(len(la.validate([ROW,dict(ROW,proto="udp")], APP, HOSTS, [], [])),2)

    def test_discovery(self):
        import json
        devices = [dict(ifname=k, addr_info=[dict(local=v, scope="global", prefixlen=24)])
                   for k,v in (("eno1","192.168.56.10"), ("br-123","172.16.5.1"),
                               ("docker0","172.17.0.1"), ("eth1","203.0.113.7"))]
        with patch("network.run",return_value=json.dumps(devices)):
            self.assertEqual(la.discover(), HOSTS)

    @patch("local_access.published",return_value=[])
    @patch("local_access.discover",return_value=HOSTS)
    def test_persistence_revision_and_replacement(self,*_):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        c=Controller(folder)
        c.state.update(docker=True,apps=[APP])
        op=dict(name="web",id=APP["id"],revision=c.instance+"-0",rules=[dict(ROW,enabled=False)])
        with patch.object(c,"clear_inbound",side_effect=AssertionError):
            c.change("lan",op)
        self.assertFalse(c.file.exists())
        self.assertEqual(Controller(folder).local.rules,c.local.rules)
        with self.assertRaises(ValueError):
            c.change("lan",op)
        self.assertEqual(c.local.scan([dict(APP,id="b"*64)])["rules"],[])
        self.assertFalse(Controller(folder).local.rules)

    @patch("local_access.published",return_value=[])
    @patch("local_access.discover",return_value=HOSTS)
    def test_unavailable_target_and_conflict_rollback(self,*_):
        folder=Path(self.enterContext(tempfile.TemporaryDirectory()))
        c=Controller(folder)
        c.state.update(docker=True,apps=[APP])
        op=dict(name="web",id=APP["id"],revision=c.instance+"-0",rules=[ROW])
        with self.assertRaisesRegex(ValueError,"listening"):
            c.change("lan",dict(op,rules=[dict(ROW,target=25)]))
        with patch("local_access.endpoint",return_value=("key","172.20.0.2")), \
             patch("local_access.Worker",side_effect=ValueError("conflict")):
            with self.assertRaisesRegex(ValueError,"conflict"):
                c.change("lan",op)
        self.assertEqual(c.local.rules,[])
        self.assertFalse(c.local.file.exists())
