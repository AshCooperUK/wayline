import json
from unittest import TestCase
from unittest.mock import patch

import network
from port_meter import PortMeter, rules


class MeterTests(TestCase):
    def setUp(self):
        self.meter = PortMeter()
        self.apps = [dict(id="a",state="running",accepting=True,_listeners={"tcp":{8080},"udp":set()})]
        self.reports = {"1":dict(mappings=[dict(name="web",id="a",proto="tcp",port=80,target=8080)])}
        self.routes = [("wlwg1","wlv01234567890","10.1.1.1","198.18.0.2","tcp",80,8080,"0.0.0.0/0")]

    def sample(self, now, count=0, connections=0):
        objects=[]
        for label in ("tcp_rx","tcp_tx","tcp_open","udp_rx","udp_tx"):
            n = connections if label=="tcp_open" else count
            elem = {"val":80,"counter":{"packets":n,"bytes":64*n}}
            objects.append({"set":{"name":"p1_"+label,"elem":[{"elem":elem}]}})
        with patch("network.run", return_value=json.dumps({"nftables":objects})), patch("port_meter.time.time",return_value=now):
            self.meter.observe(self.reports,self.apps,self.routes)
        return self.reports["1"]["meter"]["rows"][0]

    def test_live_idle_and_connection_time(self):
        self.assertEqual(self.sample(1)["status"],"waiting")
        self.assertEqual(self.sample(5,2,1)["lastConnection"],5)
        row = self.sample(9,8,1)
        self.assertEqual((row["status"],row["lastConnection"],row["lastTraffic"]),("receiving",5,9))
        self.assertEqual(self.sample(30,8,1)["status"],"idle")
        self.assertEqual(self.sample(35,12,2)["lastConnection"],35)
        self.apps[0]["_listeners"]["tcp"].clear()
        self.assertEqual(self.sample(39,12,2)["status"],"closed")

    def test_stopped_and_paused(self):
        self.apps[0].update(accepting=False,state="exited")
        self.routes.clear()
        self.assertEqual(self.sample(3)["status"],"stopped")
        self.apps[0]["state"]="running"
        self.assertEqual(self.sample(6)["status"],"paused")

    def test_meter_unavailable(self):
        with patch("network.run",side_effect=network.Failure()):
            self.meter.observe(self.reports,self.apps,self.routes)
        self.assertTrue(self.reports["1"]["meter"]["error"])
        self.assertTrue(self.apps[0]["accepting"])
        with self.assertRaises(ValueError):
            rules({"1;invalid":False})

