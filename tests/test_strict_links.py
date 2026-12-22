import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app_links as links
import network


class StrictLinks(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.manager = links.Links(root, lambda *args: None)
        self.enterContext(patch("local_access.discover", return_value=[dict(host="192.168.20.4")]))
        self.enterContext(patch("network.namespace", side_effect=lambda item:item["id"]))
        self.enterContext(patch("network.stats", return_value={"listening":{"tcp":[53,9000],"udp":[53,8081]}}))
        self.factory = self.enterContext(patch("strict_links.Relay"))
        self.worker = self.factory.return_value
        self.worker.proc.poll.return_value = None
        self.worker.listeners = {("tcp",9000):45555,("udp",8081):45556}

    def scan(self, mode="bridge", conflict=False, pending=(), bad=False, strict_dest=True):
        def app(name, ip):
            bridge = "private-"+name
            return dict(id=name, name=name, project="stack", service=name, state="running",
                        image="test", replica="1", networks=[bridge], mode="bridge",
                        _links=({bridge:(bridge,ip)},set()))
        def plan(name):
            return dict(id=name, network="private-"+name,
                        original={"internal":dict(id="bridge",settings=dict(Aliases=[name]))},
                        ports={"9000/tcp":[dict(HostIp="0.0.0.0",HostPort="9011")]})
        source, dest = app("client","172.20.0.2"), app("db","172.22.0.2")
        plans = {"db":plan("db"),"client":plan("client")}
        if mode == "none":
            del plans["client"]
            source.update(mode="none",strict=True,networks=[],_links=({},set()))
        if not strict_dest:
            del plans["db"]
            dest.update(networks=["internal"],_links=({"internal":("bridge","172.22.0.2")},
                        {("0.0.0.0","tcp",9011,9000)}))
        dest["recoveryConflict"] = conflict
        if bad:
            plans["db"]["id"] = "unrelated"
        rules = self.manager.scan([source,dest], {"client"},plans,pending)
        self.menu = source["communication"]
        self.assertNotIn("_plan",dest)
        return rules.get("client",())

    def enable(self, kind):
        key = next(o["key"] for o in self.menu["options"] if o["kind"]==kind)
        self.manager.update(dict(changes=[dict(id="client",enabled=True,targets=[key])]))

    def test_only_loopback_for_original_bridge(self):
        self.assertFalse(self.scan())
        self.enable("bridge")
        routes = self.scan()
        self.assertEqual(links.filters(routes),("",""))
        self.assertIn("--host-record=db,172.22.0.2",links.dns_flags(routes))
        rules = network.firewall("1.1.1.1",1380,routes)
        self.assertIn("tcp dport 9000 dnat ip to 127.0.0.1:45555",rules)
        self.assertIn("udp dport 8081 dnat ip to 127.0.0.1:45556",rules)
        self.assertNotIn('oifname "eth',rules)
        self.assertEqual(self.scan(),routes)
        self.factory.assert_called_once()
        self.assertFalse(self.scan(conflict=True))
        self.worker.close.assert_called_once()
        self.assertFalse(self.scan(bad=True))
        self.assertFalse(self.scan(pending=["db"]))

    def test_published_only(self):
        self.scan(mode="none")
        self.assertEqual(len(self.menu["options"]),1)
        self.enable("published")
        rules = self.scan(mode="none")
        self.assertEqual(rules,(("192.168.20.4","relay-tcp",9011,(45555,)),))
        self.assertEqual(self.scan(mode="none",strict_dest=False),rules)
        self.manager.update(dict(changes=[dict(id="client",enabled=False)]))
        self.assertFalse(self.scan(mode="none"))
        self.worker.close.assert_called_once()

    def test_unavailable_listener_never_falls_back_to_direct(self):
        self.scan()
        self.enable("published")
        self.factory.side_effect = OSError()
        self.assertFalse(self.scan())
        self.assertTrue(self.menu["relayPending"])

    def test_validate_redirects(self):
        for address,port in [("203.0.113.1",8080),("192.168.20.4",53),("127.0.0.1",8000)]:
            with self.assertRaises(ValueError):
                links.redirects([(address,"relay-udp",port,(45678,))])
