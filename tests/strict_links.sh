#!/bin/sh
# Run on a test Docker engine (28+) with IMAGE set to the local build.
set -eu
img=${IMAGE:-wayline:test}
n=wlcheck$$
src=$n-src
dst=$n-dst
for obj in "$src" "$dst" "$n-a" "$n-b"; do
 if docker inspect "$obj" >/dev/null 2>&1; then exit 1; fi
done
trap 'docker rm -f "$src" "$dst" >/dev/null 2>&1 || true;docker network rm "$n-a" "$n-b" >/dev/null 2>&1 || true' EXIT
for i in a b;do docker network create --internal --opt com.docker.network.bridge.gateway_mode_ipv4=isolated "$n-$i" >/dev/null;done
docker run -d --label io.wayline.gateway=true --name "$src" --network "$n-a" "$img" sleep 100 >/dev/null
docker run -d --label io.wayline.gateway=true --name "$dst" --network "$n-b" "$img" python -u -c '
import socketserver, threading
class Echo(socketserver.BaseRequestHandler):
 def handle(self):
  if isinstance(self.request, tuple):
   buf,sock=self.request
   sock.sendto(buf,self.client_address)
  else:self.request.sendall(self.request.recv(4096))
for cls in (socketserver.TCPServer, socketserver.UDPServer):
 server=cls(("0.0.0.0",8091),Echo)
 threading.Thread(target=server.serve_forever,daemon=True).start()
threading.Event().wait(120)
' >/dev/null
docker run -i --rm --network none --cap-add SYS_ADMIN --cap-add NET_ADMIN --security-opt no-new-privileges:true -v /var/run/docker.sock:/var/run/docker.sock:ro -v /var/run/docker/netns:/run/netns:ro,rslave "$img" python - "$src" "$dst" <<'PY'
import sys,network as net,strict_links
src,dst=[dict(id=i,mode="bridge") for i in sys.argv[1:]]
ip=next(iter(net.docker("/containers/"+dst["id"]+"/json")["NetworkSettings"]["Networks"].values()))["IPAddress"]
link=net.Link(net.namespace(src))
target=net.Link(net.namespace(dst))
pool=strict_links.Pool()
profile=dict(dns="1.1.1.1",mtu=1380)
host="192.168.90.10"
def probe(ip,port,ok=True):
 for kind in ["SOCK_STREAM","SOCK_DGRAM"]:
  result=link.inner(["python","-c",f"""import socket
s=socket.socket(socket.AF_INET,socket.{kind})
s.settimeout(.55)
s.connect(("{ip}",{port}))
s.sendall(b"echo")
assert s.recv(32)==b"echo"
print("ok")"""],optional=not ok)
  assert (result=="ok")==ok, (ip,port,kind)
 print("pass",ip,port,"allowed" if ok else "blocked")
try:
 net.run(["nft","-f","-"],net.GATEWAY)
 probe(ip,8091,False)
 target.attach(profile,2,True,strict=True)
 req={(src["id"],dst["id"],ip):(src,dst,{(host,"tcp",9081,8091),(host,"udp",9081,8091)})}
 routes,errors=pool.reconcile(req)
 assert not errors
 rules=tuple(routes[src["id"]])+((ip,"",0,()),)
 link.attach(profile,1,True,strict=True,routes=rules)
 assert "eth*" not in link.inner(["nft","list","table","inet","wl_guard"])
 probe(host,9081)
 probe(host,9082,False)
 probe(ip,8091,False)
 req[next(iter(req))][2].add((ip,"",0,0))
 routes,errors=pool.reconcile(req)
 rules=tuple(routes[src["id"]])+((ip,"self",0,("echopeer",)),)
 link.attach(profile,1,True,strict=True,routes=rules)
 probe(ip,8091)
 assert ip in link.inner(["python","-c",'import dns.resolver;r=dns.resolver.Resolver(configure=False);r.nameservers=["127.0.0.1"];print(r.resolve("echopeer.","A",lifetime=2)[0])'])
 print("alias passed")
 link.attach(profile,1,False,strict=True,routes=rules)
 assert not link.inner(["ip","route","show","default"])
 probe(host,9081,False)
 probe("192.0.2.254",443,False)
 link.attach(profile,1,True,strict=True,routes=rules)
 probe(host,9081)
 pool.reconcile({})
 link.attach(profile,1,True,strict=True)
 probe(host,9081,False)
 print("PASS")
finally:
 pool.close()
 link.stop_proxy()
 target.stop_proxy()
PY
