from pathlib import Path
import socket
import tempfile
from unittest import TestCase
from unittest.mock import patch

from controller import Controller
from test_app import CONFIG
import vpn_exit as ex


class ExitTests(TestCase):
    def test_public_only(self):
        for ip in ["10.1.2.3", "127.0.0.1", "100.64.0.3", "224.0.0.1", "::1", "bad"]:
            with self.assertRaises(ValueError):
                ex.parse_report({"ip": ip})
        with self.assertRaises(ValueError):
            ex.parse_report({"success": False, "ip": "1.1.1.1"})
        result = ex.parse_report({"ip": "1.1.1.1", "city": "  New  York "})
        self.assertEqual(result["city"], "New York")
        self.assertEqual(result["country"], "")

    def test_ip_only_fallback(self):
        with patch("vpn_exit.read_json", side_effect=[TimeoutError(), {"ip": "8.8.8.8"}]) as read:
            data = ex.lookup("10.0.0.53", 1400)
            self.assertEqual(data["ip"], "8.8.8.8")
            self.assertEqual(data["city"], "")
            self.assertEqual([c.args[0] for c in read.call_args_list], ["ipwho.is", "api.ipify.org"])
            for call in read.call_args_list:
                self.assertEqual(call.args[2:4], ("10.0.0.53", 1400))

    def test_device_failure_closes_both_socket_types(self):
        with patch.object(socket, "SO_BINDTODEVICE", 25, create=True), patch("socket.socket") as create:
            for kind in [socket.SOCK_DGRAM, socket.SOCK_STREAM]:
                sock = create.return_value
                sock.reset_mock()
                sock.setsockopt.side_effect = OSError("No tunnel")
                with self.assertRaises(OSError):
                    ex.tunnel_socket(kind, 3)
                sock.setsockopt.assert_called_once_with(socket.SOL_SOCKET, 25, b"wlwg0\0")
                sock.connect.assert_not_called()
                sock.close.assert_called_once()

    def setUp(self):
        # Queue the workers so tests can complete them out of order.
        self.thread = self.enterContext(patch("vpn_exit.threading.Thread"))
        self.clock = self.enterContext(patch("vpn_exit.time.monotonic", return_value=10))
        self.peer = self.enterContext(patch("network.peer_endpoint", return_value="192.0.2.1:51820"))
        self.enterContext(patch("network.inventory", return_value=[]))
        self.status = self.enterContext(patch.object(Controller, "tunnel", return_value="Connected"))
        self.ctl = Controller(Path(self.enterContext(tempfile.TemporaryDirectory())))
        self.ctl.change("profile", {"config": CONFIG, "name": "First"})

    def finish(self, index, report):
        job = self.thread.call_args_list[index].kwargs
        with patch("vpn_exit.lookup", side_effect=[report]):
            job["target"](*job["args"])

    def test_switch_pause_and_roam(self):
        c = self.ctl
        c.poll()
        first = ex.parse_report({"ip": "1.1.1.1", "country": "A", "city": "One"})
        second = ex.parse_report({"ip": "8.8.8.8", "country": "B", "city": "Two"})
        self.finish(0, first)
        c.poll()
        self.assertEqual(c.state["exit"]["ip"], first["ip"])
        self.clock.return_value += 299
        c.poll()
        self.assertEqual(self.thread.call_count, 1)
        self.clock.return_value += 1
        c.poll()
        self.assertEqual(self.thread.call_count, 2)
        c.change("profile", {"name": "Second", "config": CONFIG.replace("vpn.", "other.")})
        self.assertIsNone(c.state["exit"])
        c.poll()
        self.assertEqual(c.state["exit"], {"status": "checking"})
        self.finish(2, second)
        self.finish(1, first)
        c.poll()
        self.assertEqual(c.state["exit"]["city"], "Two")
        self.peer.return_value = "192.0.2.2:51820"
        c.poll()
        self.assertEqual(c.state["exit"], {"status": "checking"})
        c.change("power", {"on": False})
        self.assertIsNone(c.state["exit"])
        self.status.return_value = "Paused"
        self.finish(3, second)
        c.poll()
        self.assertIsNone(c.state["exit"])
        self.assertEqual(self.thread.call_count, 4)

    def test_retry_after_failure_and_clear_on_stale(self):
        c = self.ctl
        c.poll()
        self.finish(0, TimeoutError())
        c.poll()
        self.assertEqual(c.state["exit"], {"status": "unavailable"})
        self.assertEqual(c.state["status"], "Connected")
        self.clock.return_value += 90
        c.poll()
        self.finish(1, ex.parse_report({"ip": "8.8.8.8"}))
        c.poll()
        self.assertEqual(c.state["exit"]["ip"], "8.8.8.8")
        self.status.return_value = "Stale"
        c.poll()
        self.assertIsNone(c.state["exit"])
