import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from controller import Controller
from health import Availability, Health, probe
from tunnels import Tunnel, choose
from test_app import CONFIG


class HealthTests(TestCase):
    def test_transient_failure_and_confirmed_recovery(self):
        h = Health()
        h.record(101, 18, 'example')
        self.assertEqual(h.public("Connected")["state"], "Healthy")
        for t in (110, 130):
            h.record(t, None, None)
            self.assertFalse(h.outage)
            self.assertEqual(h.public("Connected")["state"], "Degraded")
        h.record(150, None, None)
        self.assertTrue(h.outage)
        h.backoff(150)
        h.record(156, 12, 'example')
        self.assertTrue(h.outage)
        h.record(162, 12, 'example')
        self.assertFalse(h.outage)
        self.assertEqual(h.retry, 0)

    def test_guarded_selection(self):
        r = {"0":{"status":"Reconnecting"}, "1":{"status":"Connected"}}
        self.assertEqual(choose("0","1",r), "1")
        r["1"]["status"] = "Reconnecting"
        self.assertEqual(choose("0","1",r), "0")
        r["0"]["status"] = "Paused"
        r["1"]["status"] = "Connected"
        self.assertEqual(choose("0","1",r), "0")

    def test_pause_drops_late_result(self):
        t = Tunnel("1")
        old = t.health.job = []
        t.health.backoff(100)
        with patch("network.down"), patch("network.up") as up:
            self.assertEqual(t.check({"mtu":1380}, False, 120),"Paused")
            old.append((4, "old"))
            self.assertFalse(t.health.outage)
            self.assertIsNone(t.health.job)
            self.assertIsNone(t.health.ms)
            up.assert_not_called()

    def test_retry_cap_and_opt_out(self):
        h = Health()
        for wait in [30,60,120,240,300,300]:
            h.backoff(100)
            self.assertEqual(h.retry, 100+wait)
        h.enabled = False
        with patch("health.Thread") as worker:
            h.tick("wlwg1",1380,100,True)
            worker.assert_not_called()

    def test_bind_failure_never_uses_default(self):
        with patch('health.tunnel_socket',side_effect=OSError()) as sock:
            self.assertEqual(probe('wlwg4',1380),(None,None))
            self.assertEqual([c.args[-1] for c in sock.call_args_list],['wlwg4','wlwg4'])

    def test_history_survives_restart_and_expires(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        h = Health()
        entries = {"0":{"profile":{"peer":"example","address":"10.0.0.1","endpoint":"test"}}}
        def sample(history, now):
            row = {"health":h.public("Connected")}
            history.update({"0":row},entries,now)
            return row["health"]
        history = Availability(folder)
        h.record(100000,17,'example')
        self.assertEqual(sample(history,100000)["samples"],1)
        self.assertEqual(sample(history,100005)["samples"],1)
        h.record(100020,None,None)
        self.assertEqual(sample(Availability(folder),100020)["reliability"],50)
        h.record(190000,15,'example')
        self.assertEqual(sample(history,190000)["reliability"],100)

    def test_edit_keeps_routes_and_validates_order(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        c = Controller(folder)
        c.change("profile",dict(name="London",config=CONFIG))
        c.config["bindings"]["app"] = ["0",""]
        c.change("preferences",dict(slot="0",name="New",colour="#abcdef",monitor=False))
        c.change("order",dict(order=["0"]))
        saved = Controller(folder).config
        self.assertEqual(saved["bindings"]["app"],["0",""])
        self.assertEqual(saved["profile"]["name"],"New")
        self.assertFalse(saved["monitor"])
        self.assertEqual(saved["order"],["0"])
        with self.assertRaises(ValueError):
            c.change("order",dict(order=["1"]))
        with self.assertRaises(ValueError):
            c.change("preferences",dict(slot="0",name="New",colour="invalid",monitor=True))
