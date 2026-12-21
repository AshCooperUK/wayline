"""Exercise a standard Docker bridge, fixed LAN ports and an offline controller."""
import socket
import time

from smoke import docker, image, inside, prefix, start


def main():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    name = prefix + "app"
    docker("network", "create", prefix)
    owner = None
    try:
        owner = docker("run", "-d", "--name", name, "--network", "bridge",
                       "-p", f"127.0.0.1:{port}:8123/tcp", "-p", f"127.0.0.1:{port}:8123/udp",
                       image, "python", "-m", "http.server", "8123")
        start("controller", "--cap-add", "NET_ADMIN", "--cap-add", "SYS_ADMIN",
              "--label", "io.wayline.gateway=true",
              "-v", "/var/run/docker.sock:/var/run/docker.sock:ro",
              "-v", "/var/run/docker/netns:/run/netns:ro,rslave")
        inside("controller", "python", "-c", """
import isolation, network, json, sys
item = next(a for a in network.inventory() if a["id"] == sys.argv[1])
link = network.Link(network.namespace(item))
link.attach({"dns":"1.1.1.1","mtu":1380}, 1, False)
plan = isolation.plan(item)
json.dump(plan, open("/tmp/plan","w"))
isolation.enable(plan)
""", owner)

        def web():
            for _ in range(20):
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=1) as client:
                        client.sendall(b"GET / HTTP/1.0\r\n\r\n")
                        if b"200 OK" in client.recv(256):
                            return True
                except OSError:
                    time.sleep(.3)
            return False

        assert web()
        docker("exec", "-d", name, "python", "-c",
               "import socket;s=socket.socket(2,2);s.bind(('0.0.0.0',8123));data,addr=s.recvfrom(32);s.sendto(data,addr)")
        time.sleep(.5)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
            udp.settimeout(4)
            udp.sendto(b"echo", ("127.0.0.1", port))
            assert udp.recv(32) == b"echo"
        print("PASS LAN TCP and UDP reach the original bridge container")
        docker("stop", "-t", "1", prefix+"controller")
        docker("restart", "-t", "1", name)
        assert not inside("app", "ip", "route", "list", "default")
        assert web()
        print("PASS LAN web access after app restart while gateway is stopped")
        docker("start", prefix+"controller")
        inside("controller", "python", "-c", """
import isolation,json
isolation.restore(json.load(open("/tmp/plan")))
""")
        assert web() and inside("app", "ip", "route", "list", "default")
        assert docker("inspect", "-f", "{{.Id}}", name) == owner
        print("PASS original network, ports and identity restored")
    finally:
        docker("rm","-f",prefix+"controller",check=False)
        if owner:
            label = "label=io.wayline.isolation="+owner
            for relay in docker("ps","-aq","--filter",label).split():
                docker("rm","-f",relay,check=False)
            docker("rm","-f",owner,check=False)
            for network in docker("network","ls","-q","--filter",label).split():
                docker("network","rm",network,check=False)
        docker("network","rm",prefix,check=False)


if __name__ == "__main__":
    main()
