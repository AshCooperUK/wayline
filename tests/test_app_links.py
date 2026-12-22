import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app_links as links
import network


class LocalLinks(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.c=links.Links(self.root,lambda path,d:path.write_text(json.dumps(d)))
        self.enterContext(patch("local_access.discover",return_value=[dict(host="192.168.20.4")]))
        self.enterContext(patch("network.docker",return_value={"NetworkSettings":{"Networks":{
            "internal":dict(NetworkID="one",IPAddress="172.22.1.3",Aliases=["db","bad;alias","public.example"])
        }}}))

    def scan(self,project="files",image="postgres:16",version="2",bridge="internal",ip="172.22.1.3",port=9011):
        def app(name,id,address,proj,repo):
            return dict(id=id,name=name,project=proj,service=name,replica="1",state="running",
                        mode="bridge",image=repo,_links=({bridge:("one",address)},
                        {("0.0.0.0","tcp",port,9000),("127.0.0.1","tcp",9090,80)}))
        self.source=app("web","1","172.22.1.2","files","web:latest")
        dest=app("database",version,ip,project,image)
        result=self.c.scan([self.source,dest],{"web"},set())
        self.options=self.source["communication"]["options"]
        return result.get("1",())

    def enable(self,kind="bridge"):
        selected=[o["key"] for o in self.options if o["kind"]==kind]
        self.c.update(dict(changes=[dict(id="1",enabled=True,targets=selected)]))

    def test_off_by_default_and_restore(self):
        self.assertFalse(self.scan())
        self.assertTrue(self.options[0]["suggested"])
        self.enable()
        self.c=links.Links(self.root,None)
        routes=self.scan()
        self.assertIn(("172.22.1.3","",0,("database","db")),routes)
        self.assertNotIn("172.22.1.2",links.filters(routes)[1])
        flags=links.dns_flags(routes)
        self.assertIn("--local=/db/",flags)
        self.assertNotIn("public.example",str(flags))
        self.assertTrue(self.source["communication"]["enabled"])

    def test_recreate_identity(self):
        self.scan()
        self.enable()
        self.assertIn("172.22.1.7",links.filters(self.scan(version="3",image="postgres:17",ip="172.22.1.7"))[1])
        self.assertFalse(self.scan(image="unrelated/db:17"))
        self.assertFalse(self.scan(project="other"))

    def test_no_group_wide_access(self):
        self.scan(project="other",bridge="bridge")
        self.assertFalse(any(o["suggested"] for o in self.options))
        self.assertEqual(len(self.options),2)
        self.c.observed["1"]={("192.168.20.4",9011)}
        self.scan(project="other",bridge="bridge")
        self.assertTrue(self.options[0]["suggested"])
        self.enable("published")
        routes=self.scan(project="other",bridge="bridge")
        self.assertEqual(routes,(("192.168.20.4","tcp",9011,()),))
        self.assertFalse(self.scan(project="other",bridge="bridge",port=9012))
        rules=network.firewall("1.1.1.1",1380,routes)
        self.assertIn('oifname "eth*" ip daddr 192.168.20.4 tcp dport 9011 counter accept',rules)
        self.assertIn('policy drop',rules)

    def test_off_and_back_on(self):
        self.scan()
        self.enable()
        self.c.update(dict(changes=[dict(id="1",enabled=False)]))
        self.assertFalse(self.scan())
        self.assertTrue(self.options[0]["selected"])
        self.enable()
        self.assertTrue(self.scan())

    def test_reject_invalid_or_stale_batch(self):
        self.scan()
        with self.assertRaises(ValueError):
            self.c.update(dict(changes=[dict(id="1",enabled=True,targets=[self.options[0]["key"]]),
                                        dict(id="2",enabled=True,targets=["anything"])]))
        self.assertEqual(self.c.rules,{})
        with self.assertRaises(ValueError):
            self.c.update(dict(changes=[dict(id="1",enabled=True,targets=["10.0.0.1"])]))

    def test_private_addresses_only(self):
        for ip in ("8.8.8.8","169.254.169.254","127.0.0.1","::1","",None):
            self.assertFalse(links.private(ip))
        with self.assertRaises(ValueError):
            links.filters([("8.8.8.8","tcp",80,())])
        with self.assertRaises(ValueError):
            links.filters([("192.168.1.1","udp",53,())])
        self.assertFalse(links.eligible(dict(name="test",state="running",mode="none",id="1",strict=True)))
