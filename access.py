"""Optional password sign-in alongside a permanent Docker recovery token."""
import hmac
import os
import tempfile
from pathlib import Path
from werkzeug.security import check_password_hash, generate_password_hash


class Credentials:
    def __init__(self, folder, token):
        self.token = token.encode()
        self.path = Path(folder) / "password.hash"
        try:
            self.digest = self.path.read_text(encoding="ascii").strip()
        except FileNotFoundError:
            self.digest = ""
        except (OSError, UnicodeError):
            # The Docker token must remain usable if password storage is damaged.
            self.digest = ""

    def is_token(self, value):
        return isinstance(value, str) and hmac.compare_digest(
            value.strip().encode("utf-8", "surrogatepass"), self.token)

    def matches_password(self, value):
        if not self.digest or not isinstance(value, str) or not 1 <= len(value) <= 256:
            return False
        try:
            return check_password_hash(self.digest, value)
        except (ValueError, OverflowError):
            return False

    def set_password(self, value, confirmation):
        if not isinstance(value, str) or not 12 <= len(value) <= 256 or not value.strip():
            raise ValueError("Use a password of 12 to 256 characters.")
        if value != confirmation:
            raise ValueError("The passwords do not match.")
        if self.is_token(value):
            raise ValueError("Choose a password different from your admin token.")
        try:
            digest = generate_password_hash(value, method="scrypt:32768:8:3")
        except UnicodeError:
            raise ValueError("Invalid password characters.") from None
        with tempfile.NamedTemporaryFile(dir=self.path.parent, mode="w", encoding="ascii",
                                         delete=False) as out:
            tmp = Path(out.name)
            try:
                out.write(digest + "\n")
                out.flush()
                os.fsync(out.fileno())
            except OSError:
                out.close()
                tmp.unlink(missing_ok=True)
                raise
        try:
            tmp.replace(self.path)
        finally:
            tmp.unlink(missing_ok=True)
        self.digest = digest

    def remove_password(self):
        self.path.unlink(missing_ok=True)
        self.digest = ""
