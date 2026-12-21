"""Use a temporary installation. Never access a live password or token."""
import secrets
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from server import create
from controller import Controller


class PasswordAccess(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.token = secrets.token_urlsafe(24)
        self.password = "  a long passphrase with spaces  "
        self.restart()

    def restart(self):
        self.app = create(Controller(self.dir), self.token)
        self.client = self.app.test_client()

    def post(self, op, client=None, **data):
        return (client or self.client).post("/api/"+op, base_url="https://localhost",
                                            headers={"X-Wayline":"1"}, json=data)

    def state(self, client=None):
        return (client or self.client).get("/api/state", base_url="https://localhost")

    def login(self, value, client=None):
        return self.post("login", client, token=value)

    def set_password(self, new=None, **kwargs):
        value = new or self.password
        return self.post("password", password=value, confirm=value, **kwargs)

    def test_bootstrap_and_recovery(self):
        self.assertEqual(self.set_password().status_code, 401)
        self.assertEqual(self.login(self.password).status_code, 401)
        self.assertFalse(self.login(self.token).json["auth"]["hasPassword"])
        self.assertEqual(self.set_password().status_code, 200)
        self.assertNotIn(self.password, (self.dir/"password.hash").read_text())
        self.assertNotIn("scrypt", self.state().get_data(as_text=True))
        self.assertNotIn(self.token, self.state().get_data(as_text=True))
        self.restart()
        self.assertEqual(self.login(self.password.strip()).status_code, 401)
        self.assertEqual(self.login(self.password).status_code, 200)
        other = self.client
        self.client = self.app.test_client()
        self.assertFalse(self.login(self.token).json["auth"]["verify"])
        replacement = secrets.token_urlsafe(22)
        self.assertEqual(self.set_password(replacement).status_code, 200)
        self.assertEqual(self.state(other).status_code, 401)
        self.assertEqual(self.state().status_code, 200)
        self.post("logout")
        self.assertEqual(self.login(self.password).status_code, 401)
        self.assertEqual(self.login(replacement).status_code, 200)
        self.assertEqual(self.login(self.token).status_code, 200)

    def test_validation_and_reauthentication(self):
        self.login(self.token)
        self.assertEqual(self.set_password("short").status_code, 400)
        self.assertEqual(self.set_password(self.token).status_code, 400)
        self.assertEqual(self.post("password",password=self.password,confirm="other").status_code,400)
        self.assertEqual(self.set_password().status_code,200)
        self.assertTrue(self.login(self.password).json["auth"]["verify"])
        self.assertEqual(self.set_password(current="bad").status_code,403)
        new = secrets.token_urlsafe(18)
        self.assertEqual(self.set_password(new,current=self.password).status_code,200)
        self.assertEqual(self.post("password",remove=True).status_code,403)
        self.assertEqual(self.post("password",remove=True,current=self.token).status_code,200)
        self.restart()
        self.assertEqual(self.login(new).status_code,401)
        self.assertEqual(self.login(self.token).status_code,200)

    def test_expired_token_window_and_invalid_session(self):
        with patch("server.time.monotonic",return_value=1000):
            self.login(self.token)
        with patch("server.time.monotonic",return_value=1601):
            self.assertEqual(self.set_password().status_code,403)
            self.assertEqual(self.set_password(current=self.token).status_code,200)
        with patch("server.time.monotonic",return_value=60000):
            self.assertEqual(self.set_password(current=self.token).status_code,401)

    def test_rate_limit_and_recovery(self):
        for _ in range(8):
            self.assertEqual(self.login("bad").status_code,401)
        self.assertEqual(self.login("bad").status_code,429)
        self.assertEqual(self.login(self.token).status_code,200)
        self.assertEqual(self.client.post("/api/password",base_url="https://localhost",
                                          json={"remove":True}).status_code,403)
        self.assertEqual(self.client.get("/api/password",base_url="https://localhost").status_code,405)

    def test_write_failure_preserves_existing_login(self):
        self.login(self.token)
        self.set_password()
        with patch("access.Path.replace",side_effect=OSError):
            self.assertEqual(self.set_password("different-long-passphrase",current=self.token).status_code,500)
        self.restart()
        self.assertEqual(self.login(self.password).status_code,200)
