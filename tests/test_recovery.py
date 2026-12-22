import copy
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import recovery


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.save = lambda p, v: p.write_text(json.dumps(v))
        self.store = recovery.Recovery(self.folder, self.save)
        self.app = dict(name="stack-app-1", id="first", mode="bridge", state="running",
                        project="stack", service="app", replica="1", image="registry:5443/user/app:1")
        self.name = self.app["name"]
        self.ref = dict(name=self.name, id="first")
        self.cfg = dict(apps={self.name: True}, bindings={self.name: ["2","1"]},
                        isolation={}, inbound={}, ports={"2":[dict(self.ref, port=443, target=8443,
                        proto="tcp", source="192.0.2.0/24")]})
        self.local = SimpleNamespace(rules=[dict(self.ref, enabled=on, port=8000+i,
                    sources=["192.168.1.5/32"], target=80) for i,on in enumerate((True,False))])
        self.new = dict(self.app, id="next", image="registry:5443/user/app:2")
        self.resolve([self.app])

    def resolve(self, items, now=100, original=None):
        with patch("recovery.isolation.request",return_value=original), patch("recovery.net.namespace"):
            records, self.local.rules = self.store.resolve(self.cfg,items,self.local,now,lambda msg: None)
        self.store.commit(records)

    def test_restart_during_update(self):
        rules = copy.deepcopy(self.local.rules)
        self.resolve([])
        self.store = recovery.Recovery(self.folder, self.save)
        self.resolve([self.new], 1800)
        self.assertEqual(self.cfg["ports"]["2"][0]["id"],"next")
        self.assertEqual(self.cfg["ports"]["2"][0]["source"],"192.0.2.0/24")
        self.assertEqual(self.local.rules,[dict(r,id="next") for r in rules])
        self.assertEqual(self.cfg["bindings"][self.name], ["2","1"])
        self.assertTrue(self.cfg["apps"][self.name])
        self.resolve([self.new], 1900)
        self.assertNotIn("missing",self.store.records[self.name])

    def test_compose_rename(self):
        self.cfg.update(inbound={"2":self.ref},ports={},pendingStrict=[self.name])
        self.resolve([dict(self.new,name="renamed")])
        self.assertEqual(self.cfg["inbound"]["2"],dict(name="renamed",id="next"))
        self.assertEqual(self.cfg["pendingStrict"],["renamed"])
        self.assertEqual(self.cfg["bindings"],{"renamed":["2","1"]})
        self.assertEqual(self.local.rules[0]["name"],"renamed")

    def test_different_app_cannot_take_ports(self):
        for change in (dict(image="other/app"),dict(project="other"),dict(service="other"),
                       dict(replica="2"),dict(mode="host"),dict(mode="none")):
            item = dict(self.new,**change)
            self.resolve([item])
            self.assertTrue(item["recoveryConflict"])
            self.assertEqual(self.cfg["ports"]["2"][0]["id"],"first")
            self.assertEqual(self.local.rules[0]["id"],"first")

    def test_old_id_still_exists(self):
        self.resolve([self.new], original={"Id":"first"})
        self.assertTrue(self.new["recoveryConflict"])
        self.assertEqual(self.local.rules[0]["id"],"first")

    def test_ambiguous_replica_and_staging_names(self):
        self.resolve([dict(self.new,name="another"),dict(self.new,name="other",id="third")])
        self.resolve([dict(self.new,name="abcdef123456_app")])
        self.assertEqual(self.local.rules[0]["id"],"first")

    def test_lan_only_expiration(self):
        self.cfg.update(apps={},ports={},bindings={})
        self.resolve([])
        self.resolve([],100+recovery.WINDOW-1)
        self.assertEqual(len(self.local.rules),2)
        self.resolve([],100+recovery.WINDOW)
        self.assertFalse(self.local.rules)
        self.assertFalse(self.store.records)

    def test_keep_stopped_container(self):
        self.resolve([dict(self.new,state="exited")])
        self.assertEqual(self.local.rules[0]["id"],"next")
        self.assertNotIn("missing",self.store.records[self.name])

    def test_docker_error_does_not_transfer(self):
        with patch("recovery.isolation.request",side_effect=recovery.net.Failure("offline")):
            records, rules = self.store.resolve(self.cfg,[self.new],self.local,200,lambda msg:None)
        self.assertEqual(rules[0]["id"],"first")
        self.assertEqual(records[self.name]["id"],"first")

    def test_repository(self):
        self.assertEqual(recovery.repository("registry:443/user/app:latest@sha256:abc"),"registry:443/user/app")
        self.assertEqual(recovery.repository("docker.io/library/nginx:1"),"nginx")
        self.assertFalse(recovery.repository("sha256:"+"a"*64))
