"""Explicit, directed exceptions for Docker peers. Never trust display groups or client IPs."""
import hashlib
import ipaddress
import json
import re
from collections import defaultdict

import local_access
import network as net
import recovery
import strict_links


def private(value):
    try:
        address = ipaddress.IPv4Address(value)
        return any(address in n for n in local_access.PRIVATE)
    except ValueError:
        return False


def token(*parts):
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:32]


def identity(a):
    data = recovery.identity(a)
    if data["image"] and data["project"] and data["service"] and data["replica"]:
        data.pop("id")
    return token(a["name"], data)


def endpoints(item):
    result = {}
    for name, endpoint in (item["NetworkSettings"]["Networks"] or {}).items():
        ip = endpoint.get("IPAddress")
        if endpoint.get("NetworkID") and private(ip):
            result[name] = (endpoint["NetworkID"], ip)
    pubs = {(p.get("IP"), p["Type"], p["PublicPort"],p.get("PrivatePort"))
            for p in item.get("Ports") or [] if p.get("Type") in ("tcp", "udp")
            and isinstance(p.get("PublicPort"),int) and 0 < p["PublicPort"] <= 65535
            and p["PublicPort"] != 53}
    return result, pubs


def alias_names(target, bridge, cache):
    key = (target["id"],bridge,target["_links"][0][bridge])
    if key not in cache:
        try:
            if target.get("_plan"):
                info = target["_plan"]["original"][bridge]["settings"]
            else:
                detail = net.docker("/containers/"+target["id"]+"/json")
                info = detail["NetworkSettings"]["Networks"][bridge]
                if key[2] != (info["NetworkID"],info["IPAddress"]):
                    return ()
            names = [target["name"],target.get("service",""),*(info.get("Aliases") or [])]
            cache[key] = tuple(sorted({s.lower() for s in names if isinstance(s,str)
                and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,62}", s)
                and s.lower() != "localhost" and not s.isdecimal()}))[:32]
        except (net.Failure,KeyError,TypeError):
            return ()
    return cache[key]


def eligible(a):
    mode = a.get("mode","")
    return (a.get("id") and not a.get("reason") and a.get("state")=="running"
            and not a.get("recoveryConflict") and a.get("_links")
            and mode != "host" and not mode.startswith("container:")
            and (a["_links"][0] or mode == "none"))


def topology(app, plan):
    # Match the saved bridge identity and aliases without reconnecting to it.
    if not plan:
        return not app.get("managed") and (not app.get("strict") or app["mode"] == "none")
    if plan["id"] != app["id"] or app["networks"] != [plan["network"]]:
        return False
    endpoint = app["_links"][0].get(plan["network"])
    if not endpoint:
        return False
    app["_plan"] = plan
    original = {name:(entry["id"],endpoint[1]) for name,entry in plan["original"].items()}
    published = set()
    for service, bindings in plan["ports"].items():
        internal, proto = service.split("/")
        for binding in bindings:
            port = int(binding["HostPort"])
            if port != 53:
                published.add((binding["HostIp"], proto, port, int(internal)))
    app["_links"] = original, published
    return True


class Links:
    def __init__(self, folder, save):
        self.path, self.save = folder/"app-links.json", save
        self.rules = json.loads(self.path.read_text()) if self.path.exists() else {}
        self.pool = strict_links.Pool()
        self.aliases = {}
        self.observed = {}
        self.menu = {}

    def scan(self, items, selected, isolated, pending=()):
        self.menu = {}
        routes, requests = {}, {}
        apps = [a for a in items if eligible(a) and a["name"] not in pending
                and topology(a, isolated[a["name"]] if a["name"] in isolated else None)]
        ids = {a["id"]:identity(a) for a in apps}
        self.aliases = {k:v for k,v in self.aliases.items() if k[0] in ids}
        self.observed = {k:v for k,v in self.observed.items() if k in ids}
        try:
            hosts = sorted({r["host"] for r in local_access.discover() if private(r["host"])}) if apps else []
        except (net.Failure,ValueError,KeyError,OSError):
            hosts = []
        for source in apps:
            sid = source["id"]
            key = ids[sid]
            old = self.rules.get(key,{})
            active = source["name"] in selected
            enabled = bool(old.get("enabled"))
            chosen = set(old.get("targets",[]))
            options, applied = [], []
            observed = self.observed.get(sid,set())
            src = source["_links"][0]
            for dest in apps:
                if sid == dest["id"] or dest["mode"] == "none":
                    continue
                dst, pubs = dest["_links"]
                relay = bool(source["mode"] == "none" or source.get("_plan") or dest.get("_plan"))

                def request(ip, addr, proto="", port=0, internal=0):
                    group = requests.setdefault((sid,dest["id"],ip),(source,dest,set()))
                    group[2].add((addr,proto,port,internal))

                same = bool(source.get("project") and source["project"] == dest.get("project"))
                for bridge in sorted(src.keys() & dst.keys()):
                    network, ip = dst[bridge]
                    if src[bridge][0] != network or src[bridge][1] == ip:
                        continue
                    ident = token(ids[dest["id"]],"bridge",bridge)
                    seen = any(x[0]==ip for x in observed)
                    options.append(dict(key=ident, name=dest["name"], label=bridge+(" · listening ports via private relay" if relay else " · all TCP/UDP ports"),
                                        suggested=same or seen, selected=ident in chosen, kind="bridge"))
                    if active and enabled and ident in chosen:
                        if relay:
                            request(ip,ip)
                        applied.append((ip,"self" if relay else "",0,alias_names(dest,bridge,self.aliases)))
                        # Resolve our own Docker aliases too, without creating a firewall exception.
                        if bridge!="bridge":
                            applied.append((src[bridge][1],"self",0,alias_names(source,bridge,self.aliases)))
                for bind,proto,port,internal in pubs:
                    for host in hosts:
                        if bind not in (host,"0.0.0.0"):
                            continue
                        ident = token(ids[dest["id"]],host,proto,port,internal)
                        options.append(dict(key=ident,name=dest["name"],label=f"{host} · {proto.upper()} {port}",
                                            suggested=(host,port) in observed,selected=ident in chosen,
                                            kind="published",port=port,host=host,protocol=proto))
                        if active and enabled and ident in chosen:
                            if relay:
                                request(dst[sorted(dst)[0]][1],host,proto,port,internal)
                            else:
                                applied.append((host,proto,port,()))
            options.sort(key=lambda o:(not o["selected"],not o["suggested"],o["name"],o["label"]))
            source["communication"] = dict(enabled=enabled,available=active,options=options,
                pending=len(chosen-{o["key"] for o in options}), saved=bool(chosen))
            self.menu[sid] = (key, {o["key"] for o in options}, active)
            if active and applied:
                routes[sid] = tuple(sorted(set(applied)))
        relayed, failed = self.pool.reconcile(requests)
        for sid, rules in relayed.items():
            routes[sid] = tuple(sorted(set(routes.get(sid,())) | set(rules)))
        for a in items:
            if a["id"] in failed:
                a["communication"]["relayPending"] = True
            a.pop("_plan",None)
            a.pop("_links",None)
        return routes

    def update(self,data):
        changes = data.get("changes")
        if not isinstance(changes,list) or not 1<=len(changes)<=128:
            raise ValueError("Choose one or more running services.")
        new = self.rules.copy()
        seen = set()
        for row in changes:
            if not isinstance(row,dict) or type(row.get("enabled")) is not bool or not isinstance(row.get("id"),str):
                raise ValueError("Invalid service selection.")
            sid = row["id"]
            if sid not in self.menu or sid in seen or not self.menu[sid][2]:
                raise ValueError("The service changed. Reopen Network access.")
            seen.add(sid)
            key, valid, _ = self.menu[sid]
            current = new.get(key,{}).get("targets",[])
            if row["enabled"]:
                targets = row.get("targets")
                if (not isinstance(targets,list) or not targets or len(targets)>256
                        or any(not isinstance(t,str) or t not in valid for t in targets)):
                    raise ValueError("Choose detected destinations. Reopen Network access if an app changed.")
                current = sorted(set(targets) | (set(current)-valid))
            new[key] = dict(enabled=row["enabled"],targets=current)
        try:
            self.save(self.path,new)
        except OSError:
            raise ValueError("Could not save local connections.") from None
        self.rules = new


def filters(routes):
    keep,allow = [],[]
    for ip,proto,port,_ in routes:
        if not private(ip):
            raise ValueError("Only local addresses are allowed.")
        if proto=="self" or proto in ("relay-tcp","relay-udp"):
            continue
        if proto in ("tcp","udp") and 0 < port <= 65535 and port != 53:
            rule = f"ip daddr {ip} {proto} dport {port}"
        elif not proto and not port:
            rule = f"ip daddr {ip} meta l4proto {{ tcp, udp }}"
        else:
            raise ValueError("Invalid local service.")
        keep.append(rule+" counter return")
        allow.append('oifname "eth*" '+rule+' counter accept')
    return "\n  ".join(keep),"\n  ".join(allow)


def redirects(routes):
    rules = []
    for ip, proto, port, listeners in routes:
        if proto not in ("relay-tcp","relay-udp"):
            continue
        listener, = listeners
        if (not private(ip) or type(port) is not int or not 0 < port <= 65535
                or port == 53 or type(listener) is not int or not 0 < listener <= 65535):
            raise ValueError("Invalid private relay.")
        rules.append(f"ip daddr {ip} {proto[6:]} dport {port} dnat ip to 127.0.0.1:{listener}")
    return "\n  ".join(rules)


def dns_flags(routes):
    owners = defaultdict(set)
    for ip,proto,_,names in routes:
        if proto in ("","self"):
            for name in names:
                owners[name].add(ip)
    flags=[]
    for name,addresses in sorted(owners.items()):
        flags.append("--local=/"+name+"/")
        if len(addresses)==1:
            flags.append("--host-record="+name+","+next(iter(addresses)))
    return flags
