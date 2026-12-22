import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
import network
from controller import Controller
from test_app import CONFIG


class NotificationTests(TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)
        self.c = Controller(self.path)
        self.c.change("profile", dict(name="Test VPN", config=CONFIG))
        self.c.config["apps"] = {"gone": True, "sleep": True}
        self.c.config["bindings"] = {"gone": ["0", ""]}
        self.rows = [dict(name="sleep", id="zz", state="exited", reason="Exited",
                          exitCode=143, mode="bridge", networks=[])]
        self.poll()
        self.data = dict(id=self.find("gone")["id"], name="gone", revision=self.c.state["revision"])

    def poll(self):
        with patch("network.inventory", return_value=[dict(r) for r in self.rows]), patch.object(self.c, "tunnel", return_value="Connecting"):
            self.c.poll()

    def find(self, name):
        return next(n for n in self.c.state["notifications"] if n["name"] == name)

    def test_acknowledge_and_restart(self):
        self.assertEqual(self.find("sleep")["kind"], "info")
        self.assertEqual(self.find("gone")["kind"], "missing")
        self.assertNotIn("key", self.find("sleep"))
        ids = [self.find("sleep")["id"], self.find("gone")["id"]]
        self.c.change("notifications", dict(ids=ids, action="read"))
        self.c.change("notifications", dict(ids=ids[:1], action="dismiss"))
        self.poll()
        self.assertTrue(self.find("gone")["read"])
        self.assertFalse(self.find("gone")["dismissed"])
        self.assertTrue(self.find("sleep")["dismissed"])
        self.assertEqual(self.c.config["apps"], {"gone": True, "sleep": True})
        self.assertEqual(self.c.state["revision"], self.data["revision"])
        self.assertEqual(Controller(self.path).notifications.public(), self.c.state["notifications"])
        self.c.change("notifications", dict(ids=ids, action="restore"))
        self.assertFalse(self.find("sleep")["dismissed"])

    def test_recovery_recurrence_and_changed_error(self):
        old = self.find("sleep")["id"]
        self.c.change("notifications", dict(ids=[old], action="dismiss"))
        self.rows[0]["exitCode"] = 137
        self.poll()
        self.assertEqual(self.find("sleep")["kind"], "warning")
        self.assertFalse(self.find("sleep")["dismissed"])
        self.rows[0].update(state="running", reason="")
        with patch("network.namespace", return_value="key"), patch("network.Link"), patch("network.stats", side_effect=network.Failure()):
            self.poll()
        self.assertEqual([n["name"] for n in self.c.state["notifications"]], ["gone"])
        self.rows[0].update(state="exited", reason="Exited", exitCode=143)
        self.poll()
        self.c.change("notifications", dict(ids=[old], action="dismiss"))
        self.assertNotEqual(self.find("sleep")["id"], old)
        self.assertFalse(self.find("sleep")["read"])

    def test_forget_rechecks_docker(self):
        for response in ({"Id":"returned"}, network.Failure()):
            with patch("isolation.request", side_effect=[response]), self.assertRaises(ValueError):
                self.c.change("forget", self.data)
            self.assertTrue(self.c.config["apps"]["gone"])
        for fields in (dict(name="sleep"), dict(revision="stale"), dict(id="obsolete")):
            with self.assertRaises(ValueError):
                self.c.change("forget", {**self.data, **fields})
        self.c.state["docker"] = False
        with self.assertRaises(ValueError):
            self.c.change("forget", self.data)

    def test_forget_only_missing_rule(self):
        self.c.config["ports"] = {"0":[{"name":"gone"}]}
        self.c.config["cleanup"] = ["gone", "other"]
        with patch("isolation.request", return_value=None) as inspect:
            self.c.change("forget", self.data)
            inspect.assert_called_once_with("GET", "/containers/gone/json", missing=True)
        self.poll()
        cfg = Controller(self.path).config
        self.assertEqual(cfg["apps"], {"sleep":True})
        self.assertEqual(cfg["cleanup"], ["other"])
        self.assertEqual(cfg["bindings"], {})
        self.assertEqual(cfg["ports"], {})
        self.assertEqual([n["name"] for n in self.c.state["notifications"]], ["sleep"])

    def test_docker_unavailable_does_not_resolve(self):
        self.c.change("notifications", dict(ids=[self.data["id"]], action="dismiss"))
        with patch("network.inventory", side_effect=network.Failure("offline")), patch.object(self.c, "tunnel", return_value="Connecting"):
            self.c.poll()
        self.poll()
        self.assertTrue(self.find("gone")["dismissed"])

    def test_prune_only_after_grace_and_docker_confirmation(self):
        import time
        now = int(time.time())
        for n in self.c.notifications.active:
            n["since"] = now - 270
        with patch("isolation.request", return_value=None) as inspect:
            self.poll()
            self.poll()
            inspect.assert_not_called()
        for n in self.c.notifications.active:
            n["since"] = now - 310
        for value in (network.Failure("offline"), {"Id":"replacement"}):
            with patch("isolation.request", side_effect=[value]):
                self.poll()
                self.assertIn("gone",self.c.config["apps"])
                self.poll()
                self.poll()
        with patch("isolation.request",return_value=None):
            self.poll()
        self.assertEqual(Controller(self.path).config["apps"],{"sleep":True})
        self.assertEqual([n["name"] for n in self.c.state["notifications"]],["sleep"])

