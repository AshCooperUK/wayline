"""Single controller process with a threaded HTTPS web server."""
import collections
import ipaddress
import os
import secrets
import subprocess
import threading
import time
from pathlib import Path
from flask import Flask, request, jsonify, abort
from controller import Controller
from access import Credentials
import verify
from connections import Monitor
from peer_names import PeerNames

ROOT = Path(__file__).parent


def create(controller, token):
    app = Flask(__name__, static_folder=str(ROOT / "web"), static_url_path="")
    app.config["MAX_CONTENT_LENGTH"] = 65536
    monitor = Monitor()
    names = PeerNames(controller.file.parent / "peer-domains.json")
    sessions = {}
    failures = collections.defaultdict(list)
    lock = threading.Lock()
    credentials = Credentials(controller.file.parent, token)

    def limited(addr, now):
        failures[addr] = [t for t in failures[addr] if now - t < 60]
        return len(failures[addr]) >= 8

    def auth_info(fresh_token):
        return {"hasPassword": bool(credentials.digest), "verify": not fresh_token}

    def issue_session(now, via_token):
        new_id = secrets.token_urlsafe(32)
        sessions[new_id] = (now + 43200, now + 600 if via_token else 0)
        r = jsonify(ok=True, auth=auth_info(via_token))
        r.set_cookie("__Host-wayline", new_id, secure=True, httponly=True, samesite="Strict", max_age=43200)
        return r

    @app.after_request
    def headers(r):
        r.headers.update({"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'self'; img-src 'self' https:; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
            "Referrer-Policy": "no-referrer"})
        return r

    @app.get("/")
    def index():
        return app.send_static_file("index.html")

    @app.route("/api/<op>", methods=["GET", "POST"])
    def api(op):
        sid = request.cookies.get("__Host-wayline", "")
        if request.method == "POST" and (request.headers.get("X-Wayline") != "1" or not request.is_json):
            abort(403)
        body = request.get_json() if request.method == "POST" else {}
        if not isinstance(body, dict):
            return jsonify(error="Invalid request."), 400
        with lock:
            now = time.monotonic()
            expires, fresh_until = sessions.get(sid, (0, 0))
            addr = request.remote_addr
            if op == "login" and request.method == "POST":
                value = body.get("token")
                via_token = credentials.is_token(value)
                if not via_token:
                    if limited(addr, now):
                        return jsonify(error="Too many attempts. Wait a minute or use your admin token."), 429
                    if not credentials.matches_password(value):
                        failures[addr].append(now)
                        return jsonify(error="Check your password or admin token."), 401
                failures.pop(addr, None)
                for k in list(sessions):
                    if sessions[k][0] <= now or k == sid:
                        del sessions[k]
                return issue_session(now, via_token)
            if expires <= now:
                return jsonify(error="Sign in to continue."), 401
            if request.method == "GET" and op == "state":
                state = monitor.enrich(controller.state)
                hosts = (state.get("local") or {}).get("hosts", [])
                try:
                    client = ipaddress.ip_address(addr)
                    nearby = [h["host"] for h in hosts if client in ipaddress.ip_network(h["network"])]
                except ValueError:
                    nearby = []
                return jsonify(**state, nearby=nearby[0] if len(nearby) == 1 else None,
                               auth=auth_info(fresh_until > now))
            if request.method != "POST":
                abort(405)
            if op == "logout":
                sessions.pop(sid, None)
                r = jsonify(ok=True)
                r.delete_cookie("__Host-wayline", secure=True)
                return r
            if op == "password":
                if fresh_until <= now and not credentials.is_token(body.get("current")):
                    if limited(addr, now):
                        return jsonify(error="Too many attempts. Wait a minute or use your admin token."), 429
                    if not credentials.matches_password(body.get("current")):
                        failures[addr].append(now)
                        return jsonify(error="Enter your current password or admin token."), 403
                try:
                    if body.get("remove") is True:
                        credentials.remove_password()
                    else:
                        credentials.set_password(body.get("password"), body.get("confirm"))
                except ValueError as exc:
                    return jsonify(error=str(exc)), 400
                except OSError:
                    return jsonify(error="Could not update the password. Check the data volume."), 500
                failures.pop(addr, None)
                sessions.clear()
                return issue_session(now, False)
        try:
            if op == "connections":
                return jsonify(monitor.read(controller.state))
            if op == "peer-names":
                return jsonify(names=names.get(monitor, controller.state, body))
            if op == "map-host":
                # Optional operator-provided public IP, resolved entirely offline.
                path = controller.file.parent / "map-ip"
                try:
                    address = str(ipaddress.ip_address(path.read_text().strip()))
                    pin = monitor.locate(address)
                    if pin:
                        return jsonify(**pin, checked=int(path.stat().st_mtime))
                except (OSError, ValueError):
                    pass
                return jsonify({})
            if op == "verify":
                return jsonify(verify.check(controller, body.get("name")))
            if op == "history":
                return jsonify(points=controller.history.series(body.get("period"), body.get("name", ""), int(time.time())))
            controller.change(op, body)
            return jsonify(ok=True)
        except ValueError as exc:
            return jsonify(error=str(exc)), 400

    return app


if __name__ == "__main__":
    from gunicorn.app.base import BaseApplication
    os.umask(0o077)
    folder = Path("/data")
    folder.chmod(0o700)
    tokenfile = folder / "admin-token"
    if not tokenfile.exists():
        tokenfile.write_text(secrets.token_urlsafe(24) + "\n")
    token = tokenfile.read_text().strip()
    if len(token) < 24:
        raise SystemExit("Invalid admin token file")
    cert, key = folder / "cert.pem", folder / "key.pem"
    if not (cert.exists() and key.exists()):
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:3072", "-nodes", "-days", "730",
                        "-subj", "/CN=Wayline", "-keyout", key, "-out", cert],
                       check=True, stderr=subprocess.DEVNULL)

    class Server(BaseApplication):
        def load_config(self):
            for k, v in dict(bind="0.0.0.0:8787", workers=1, threads=6, certfile=str(cert),
                             keyfile=str(key), umask=0o077, timeout=45, forwarded_allow_ips="").items():
                self.cfg.set(k, v)

        def load(self):
            controller = Controller(folder)
            threading.Thread(target=controller.loop, daemon=True).start()
            return create(controller, token)

    Server().run()
