"""One fixed LAN listener. Only the bound socket stays in the host namespace."""
import asyncio
import contextlib
import ipaddress
import json
import os
import socket
import struct
import sys
import time


def enter(key):
    with open("/run/netns/" + key, "rb") as f:
        os.setns(f.fileno(), os.CLONE_NEWNET)


async def serve(listener, control, rule, ip):
    nets = [ipaddress.IPv4Network(n) for n in rule["sources"]]
    dest = (ip, rule["target"])
    loop = asyncio.get_running_loop()
    stats = dict(opened=0, denied=0, failed=0, last=0, rx=0, tx=0, packets=0)
    sessions = {}

    def allowed(addr):
        if any(ipaddress.IPv4Address(addr[0]) in n for n in nets):
            return True
        stats["denied"] += 1
        return False

    def local_sock(kind):
        s = socket.socket(socket.AF_INET, kind)
        # The target must still belong to this namespace. Never follow a
        # default route if Docker has since removed the bridge address.
        s.setsockopt(socket.SOL_SOCKET, socket.SO_DONTROUTE, 1)
        s.bind((ip, 0))
        s.setblocking(False)
        return s

    async def pump(reader, writer, key):
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
            stats[key] += len(data)
        writer.write_eof()

    def sample(sock):
        # Linux tcp_info.tcpi_segs_out/in, including control segments.
        with contextlib.suppress(OSError, struct.error, ValueError):
            total = sum(struct.unpack_from("=II", sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_INFO, 144), 136))
            stats["packets"] += max(0, total - sessions[sock])
            sessions[sock] = total

    async def handle(reader, writer):
        if not allowed(writer.get_extra_info("peername")) or len(sessions) >= 256:
            writer.close()
            return
        sock = writer.get_extra_info("socket")
        sessions[sock] = 0
        upstream = None
        try:
            with local_sock(socket.SOCK_STREAM) as s:
                async with asyncio.timeout(6):
                    await loop.sock_connect(s, dest)
                    remote, upstream = await asyncio.open_connection(sock=s.dup())
                stats["opened"] += 1
                stats["last"] = int(time.time())
                async with asyncio.TaskGroup() as tasks:
                    tasks.create_task(pump(reader, upstream, "rx"))
                    tasks.create_task(pump(remote, writer, "tx"))
        except (OSError, ExceptionGroup):
            stats["failed"] += 1
        finally:
            sample(sock)
            sessions.pop(sock, None)
            writer.close()
            if upstream:
                upstream.close()

    async def exchange(addr, queue):
        try:
            with local_sock(socket.SOCK_DGRAM) as s:
                s.connect(dest)
                async def send():
                    while True:
                        data = await asyncio.wait_for(queue.get(), 60)
                        await loop.sock_sendall(s, data)
                        stats["rx"] += len(data)
                        stats["packets"] += 1
                        stats["last"] = int(time.time())

                async def receive():
                    while True:
                        data = await loop.sock_recv(s, 65535)
                        await loop.sock_sendto(listener, data, addr)
                        stats["tx"] += len(data)
                        stats["packets"] += 1

                async with asyncio.TaskGroup() as tasks:
                    tasks.create_task(send())
                    tasks.create_task(receive())
        except (OSError, ExceptionGroup):
            pass
        finally:
            sessions.pop(addr, None)

    async def udp():
        while True:
            data, addr = await loop.sock_recvfrom(listener, 65535)
            if not allowed(addr):
                continue
            if addr not in sessions:
                if len(sessions) >= 256:
                    continue
                sessions[addr] = asyncio.Queue(16)
                asyncio.create_task(exchange(addr, sessions[addr]))
            with contextlib.suppress(asyncio.QueueFull):
                sessions[addr].put_nowait(data)
            await asyncio.sleep(0)

    tcp = rule["proto"] == "tcp"
    with local_sock(listener.type):
        pass
    if control is not None:
        control.send(b"ready")
        control.settimeout(12)
        if control.recv(1) != b"+":
            return
        control.setblocking(False)
        loop.add_reader(control, lambda: os._exit(0))
    if tcp:
        server = await asyncio.start_server(handle, sock=listener)
    else:
        task = asyncio.create_task(udp())
    if control is None:
        await (server.serve_forever() if tcp else task)
        return
    while True:
        if tcp:
            for sock in list(sessions):
                sample(sock)
        elif task.done():
            task.result()
        with contextlib.suppress(BlockingIOError):
            control.send(json.dumps(stats).encode())
        await asyncio.sleep(1)


if __name__ == "__main__":
    channel = socket.socket(fileno=int(sys.argv[1]))
    rule, key, ip, dev = json.loads(sys.argv[2])
    enter("default")
    kind = socket.SOCK_STREAM if rule["proto"] == "tcp" else socket.SOCK_DGRAM
    listener = socket.socket(socket.AF_INET, kind)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, dev.encode() + b"\0")
    if kind == socket.SOCK_STREAM:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind((rule["host"], rule["port"]))
    if kind == socket.SOCK_STREAM:
        listener.listen(128)
    listener.setblocking(False)
    enter(key)
    os.setgroups([])
    os.setgid(65534)
    os.setuid(65534)
    asyncio.run(serve(listener, channel, rule, ip))
