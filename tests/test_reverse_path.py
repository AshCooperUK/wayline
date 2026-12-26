from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import network
import reverse_path as rp


class ReversePathTest(unittest.TestCase):
    def test_only_effective_strict_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("all", "default", "eth0", "wltun0"):
                (root / name).mkdir()
                (root / name / "rp_filter").write_text("1")
            interface = root / "wltun0/rp_filter"
            for common in range(3):
                for local in range(3):
                    with self.subTest(common=common, local=local):
                        (root / "all/rp_filter").write_text(str(common))
                        interface.write_text(str(local))
                        with patch.object(rp, "_set_loose", side_effect=lambda: interface.write_text("2")) as apply:
                            rp.configure(root)
                            rp.configure(root)
                        strict = max(common, local) == 1
                        self.assertEqual(apply.call_count, int(strict))
                        self.assertEqual(interface.read_text(), "2" if strict else str(local))
                        self.assertEqual((root / "all/rp_filter").read_text(), str(common))
                        for name in ("default", "eth0"):
                            self.assertEqual((root / name / "rp_filter").read_text(), "1")

    def test_missing_link_or_failed_readback_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(rp, "_set_loose") as apply:
            root = Path(tmp)
            (root / "all").mkdir()
            (root / "all/rp_filter").write_text("1")
            with self.assertRaises(FileNotFoundError):
                rp.configure(root)
            apply.assert_not_called()
            (root / "wltun0").mkdir()
            (root / "wltun0/rp_filter").write_text("1")
            with self.assertRaisesRegex(OSError, "did not apply"):
                rp.configure(root)

    @patch.object(network, "run", return_value="")
    def test_attach_configures_before_routing_and_stops_on_failure(self, run):
        link = network.Link("123456789abc")
        helper = link.prefix + [sys.executable, str(Path(network.__file__).with_name("reverse_path.py"))]
        profile = {"dns": "192.0.2.1", "mtu": 1380}
        link.attach(profile, 1, False)
        self.assertNotIn(helper, [c.args[0] for c in run.call_args_list])

        def refuse(cmd, *args, **kwargs):
            if cmd == helper:
                raise network.Failure("refused")
            return ""

        run.side_effect = refuse
        with self.assertRaisesRegex(network.Failure, "refused"):
            link.attach(profile, 1, True)
        calls = [c.args[0] for c in run.call_args_list]
        self.assertEqual(calls[-1], helper)
        self.assertEqual(calls[-2], link.prefix + ["ip", "link", "set", "wltun0", "mtu", "1380", "up"])
        self.assertTrue(any(c == link.prefix + ["nft", "-f", "-"] for c in calls))
        self.assertIsNone(link.signature)
        self.assertIsNone(link.proxy)
