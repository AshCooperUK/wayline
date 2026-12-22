"""Fixed loopback relays between independent Docker namespaces. No host sockets."""
import asyncio
import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import local_worker


async def relay(channel, listeners, ip):
    loop = asyncio.get_running_loop()
    loop.add_reader(channel, lambda: os._exit(0))
    # Listener sockets stay in the caller. All new sockets are opened inside
    # the destination and bound to its own address with SO_DONTROUTE.
    channel.send(json.dumps([s.getsockname()[1] for s, _ in listeners]).encode())
    await asyncio.gather(*(local_worker.serve(s, None, rule, ip) for s, rule in listeners))


def worker(channel, source, dest, ip, ports):
    local_worker.enter(source)
    listeners = []
    for proto, port in ports:
        kind = socket.SOCK_STREAM if proto == "tcp" else socket.SOCK_DGRAM
        s = socket.socket(socket.AF_INET, kind)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, b"lo\0")
        s.bind(("127.0.0.1", 0))
        if s.getsockname()[1] == 53647:
            raise OSError("Reserved DNS port")
        if kind == socket.SOCK_STREAM:
            s.listen(128)
        s.setblocking(False)
        listeners.append((s, dict(proto=proto, target=port, sources=["0.0.0.0/0"])))
    local_worker.enter(dest)
    os.setgroups([])
    os.setgid(65534)
    os.setuid(65534)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as check:
        check.bind((ip, 0))
    asyncio.run(relay(channel, listeners, ip))


class Relay:
    def __init__(self, source, dest, ip, ports):
        self.channel, child = socket.socketpair(type=socket.SOCK_SEQPACKET)
        with child:
            self.proc = subprocess.Popen(
                [sys.executable, str(Path(__file__).resolve()), str(child.fileno()),
                 json.dumps([source, dest, ip, ports])], pass_fds=(child.fileno(),))
        try:
            self.channel.settimeout(2)
            self.listeners = dict(zip(ports, json.loads(self.channel.recv(4096)), strict=True))
        except (OSError, ValueError):
            self.close()
            raise ValueError("Private app relay unavailable") from None

    def close(self):
        self.channel.close()
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait()


class Pool:
    def __init__(self):
        self.live = {}

    def reconcile(self, requests):
        import network as net
        desired, result, failed = {}, {}, set()
        keys, listening = {}, {}
        starts = 0
        for (sid, did, ip), entries in requests.items():
            source, dest, endpoints = entries
            try:
                for item in (source, dest):
                    if item["id"] not in keys:
                        keys[item["id"]] = net.namespace(item)
                caller, target = keys[sid], keys[did]
                if caller == target:
                    raise ValueError
                mappings = set()
                for addr, proto, port, internal in endpoints:
                    if proto:
                        mappings.add((addr, proto, port, internal))
                    else:
                        if target not in listening:
                            listening[target] = net.stats(target)["listening"]
                        for kind, ports in listening[target].items():
                            mappings.update((addr, kind, p, p) for p in ports if p != 53)
                if not mappings or len(mappings) > 256:
                    raise ValueError
                ports = tuple(sorted({(kind, p) for _, kind, _, p in mappings}))
                if any(kind not in ("tcp", "udp") or type(p) is not int or
                       not 0 < p <= 65535 or p == 53 for kind, p in ports):
                    raise ValueError
                key = (sid, did, caller, target, ip, ports)
                active = self.live.get(key)
                if not active or active.proc.poll() is not None:
                    if active:
                        self.live.pop(key).close()
                    if len(self.live) + starts >= 128 or starts >= 8:
                        raise ValueError
                    starts += 1
                    active = Relay(caller, target, ip, ports)
                desired[key] = active
                for addr, kind, port, internal in mappings:
                    result.setdefault(sid, []).append(
                        (addr, "relay-"+kind, port, (active.listeners[kind, internal],)))
            except (net.Failure, OSError, ValueError):
                failed.add(sid)
        for k in self.live.keys() - desired.keys():
            self.live[k].close()
        self.live = desired
        return result, failed

    def close(self):
        for active in self.live.values():
            active.close()
        self.live.clear()


if __name__ == "__main__":
    worker(socket.socket(fileno=int(sys.argv[1])), *json.loads(sys.argv[2]))
