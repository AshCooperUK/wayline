"""Measure the public IPv4 exit using only sockets bound to WireGuard."""
import http.client
import ipaddress
import json
import socket
import ssl
import threading
import time

import dns.message
import dns.query
import dns.rdatatype

import network as net


def tunnel_socket(kind, timeout, dev=net.WG):
    sock = socket.socket(socket.AF_INET, kind)
    try:
        sock.settimeout(timeout)
        if dev is not None:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, dev.encode() + b"\0")
        return sock
    except Exception:
        sock.close()
        raise


def resolve(host, resolver, dev=net.WG):
    # Neither libc's default resolver nor proxy environment variables are used.
    query = dns.message.make_query(host + ".", "A")
    with tunnel_socket(socket.SOCK_DGRAM, 3, dev) as sock:
        reply = dns.query.udp(query, str(ipaddress.IPv4Address(resolver)), timeout=3, sock=sock)
    for answer in reply.answer:
        if answer.rdtype == dns.rdatatype.A:
            for record in answer:
                address = ipaddress.IPv4Address(record.address)
                if address.is_global and not address.is_multicast:
                    return str(address)
    raise ValueError("No public IPv4 record")


def read_json(host, path, resolver, mtu, dev=net.WG):
    ip = resolve(host, resolver, dev)
    with tunnel_socket(socket.SOCK_STREAM, 5, dev) as sock:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_MAXSEG, min(1280, mtu - 40))
        sock.connect((ip, 443))
        with ssl.create_default_context().wrap_socket(sock, server_hostname=host) as secure:
            secure.sendall((f"GET {path} HTTP/1.1\r\nHost: {host}\r\n"
                            "User-Agent: Wayline/0.7.2\r\nAccept: application/json\r\n"
                            "Connection: close\r\n\r\n").encode("ascii"))
            with http.client.HTTPResponse(secure) as response:
                response.begin()
                if response.status != 200:
                    raise ValueError("Exit lookup unavailable")
                return json.loads(response.read(16384))


def parse_report(data):
    address = ipaddress.IPv4Address(data["ip"])
    if data.get("success") is False or not address.is_global or address.is_multicast:
        raise ValueError("No public address returned")

    def label(key):
        text = data.get(key)
        return " ".join(text.split())[:80] if isinstance(text, str) else ""

    return dict(ip=str(address), city=label("city"), country=label("country"), code=label("country_code")[:2].upper(),
                checked=int(time.time()))


def lookup(resolver, mtu, dev=net.WG):
    try:
        return parse_report(read_json("ipwho.is", "/?fields=success,ip,city,country,country_code", resolver, mtu, dev))
    except Exception:
        # Keep the address visible if the location provider is rate limited.
        return parse_report(read_json("api.ipify.org", "/?format=json", resolver, mtu, dev))


class ExitMonitor:
    """One cached result per tunnel generation. Old workers cannot republish."""
    def __init__(self, dev=net.WG):
        self.dev = dev
        self.lock = threading.Lock()
        self.generation = 0
        self.reset()

    def reset(self):
        with self.lock:
            self.generation += 1
            self.pending = False
            self.next_check = 0
            self.result = self.previous = None

    def sample(self, profile):
        with self.lock:
            if not self.pending and time.monotonic() >= self.next_check:
                self.pending = True
                threading.Thread(target=self._worker,
                                 args=(self.generation, profile["dns"], profile["mtu"]),
                                 daemon=True).start()
            if self.result:
                return dict(self.result, status="ready")
            response = {"status": "checking" if self.pending else "unavailable"}
            if self.previous and 0 <= time.time()-self.previous["checked"] < 900:
                response["previous"] = self.previous
            return response

    def _worker(self, generation, resolver, mtu):
        try:
            result = lookup(resolver, mtu, self.dev)
        except Exception:
            result = None
        with self.lock:
            if self.generation != generation:
                return
            self.pending = False
            self.result = result
            if result:
                self.previous = result
            complete = result and result["city"] and result["country"]
            self.next_check = time.monotonic() + (300 if complete else 90)
