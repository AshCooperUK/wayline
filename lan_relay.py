"""Unprivileged, fixed-target LAN port relay. No Docker socket or host mounts."""
import asyncio
import contextlib
import ipaddress
import json
import socket
import sys

LAN = tuple(map(ipaddress.ip_network, ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12",
                                        "192.168.0.0/16", "100.64.0.0/10", "169.254.0.0/16")))


def local(address):
    return any(ipaddress.ip_address(address) in network for network in LAN)


async def target(host, network):
    records = await asyncio.get_running_loop().getaddrinfo(host, None, family=socket.AF_INET)
    for record in records:
        ip = record[4][0]
        if ipaddress.ip_address(ip) in network:
            return ip
    raise OSError("App is offline")


async def pipe(reader, writer):
    while data := await reader.read(65536):
        writer.write(data)
        await writer.drain()
    writer.write_eof()


async def stream(reader, writer, host, network, port):
    upstream = None
    try:
        if not local(writer.get_extra_info("peername")[0]):
            return
        async with asyncio.timeout(8):
            ip = await target(host, network)
            remote, upstream = await asyncio.open_connection(ip, port)
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(pipe(reader, upstream))
            tasks.create_task(pipe(remote, writer))
    except (OSError, TimeoutError, ExceptionGroup):
        pass
    finally:
        writer.close()
        if upstream:
            upstream.close()


class Datagram(asyncio.DatagramProtocol):
    def __init__(self, host, network, port):
        self.host, self.network, self.port = host, network, port
        self.sessions = {}

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        if not local(addr[0]):
            return
        if addr not in self.sessions:
            if len(self.sessions) >= 256:
                return
            self.sessions[addr] = asyncio.Queue(16)
            asyncio.create_task(self.exchange(addr, self.sessions[addr]))
        with contextlib.suppress(asyncio.QueueFull):
            self.sessions[addr].put_nowait(data)

    async def exchange(self, addr, queue):
        loop = asyncio.get_running_loop()
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.setblocking(False)
                sock.connect((await target(self.host, self.network), self.port))

                async def send():
                    while True:
                        await loop.sock_sendall(sock, await asyncio.wait_for(queue.get(), 60))

                async def receive():
                    while True:
                        self.transport.sendto(await loop.sock_recv(sock, 65535), addr)

                async with asyncio.TaskGroup() as tasks:
                    tasks.create_task(send())
                    tasks.create_task(receive())
        except (OSError, ExceptionGroup):
            pass
        finally:
            self.sessions.pop(addr, None)


async def serve(host, subnet, ports):
    loop = asyncio.get_running_loop()
    network = ipaddress.ip_network(subnet)
    listeners = []
    for port, proto in ports:
        if proto == "tcp":
            listeners.append(await asyncio.start_server(
                lambda r, w, p=port: stream(r, w, host, network, p), "0.0.0.0", port))
        else:
            listeners.append(await loop.create_datagram_endpoint(
                lambda p=port: Datagram(host, network, p), local_addr=("0.0.0.0", port)))
    await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(serve(sys.argv[1], sys.argv[2], json.loads(sys.argv[3])))
