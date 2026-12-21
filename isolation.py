"""Move a guarded container between Docker bridges without replacing the app."""
import http.client
import ipaddress
import json
import secrets
import socket

import network as net
from lan_relay import local

OWNER = "io.wayline.isolation"
OPTION = "com.docker.network.bridge.gateway_mode_ipv4"


def request(method, path, body=None, missing=False):
    conn = net.Engine("localhost")
    try:
        conn.request(method, path, None if body is None else json.dumps(body),
                     {"Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status == 404 and missing:
            return None
        if not 200 <= response.status < 300:
            problem = json.loads(response.read()).get("message", "")
            if "address already in use" in problem or "port is already allocated" in problem:
                raise net.Failure("A published port is already in use. Check Docker port assignments.")
            if "gateway" in problem.lower():
                raise net.Failure("Docker could not set its gateway. Check for conflicting routes.")
            raise net.Failure(f"Docker could not {method} {path.split('/')[1]} (HTTP {response.status})")
        data = response.read()
        return json.loads(data) if data else {}
    except (OSError, http.client.HTTPException, ValueError):
        raise net.Failure("Docker did not complete the network operation.") from None
    finally:
        conn.close()


def plan(app):
    if int(net.docker("/version")["Version"].split(".")[0]) < 28:
        raise net.Failure("Strict startup requires Docker Engine 28 or later.")
    key = net.namespace(app)
    if not net.Link(key).owned():
        raise net.Failure("Wait for VPN Guard to attach first.")
    info = net.docker("/containers/" + app["id"] + "/json")
    host = info["HostConfig"]
    networks = info["NetworkSettings"]["Networks"]
    if not networks or host.get("Links") or host.get("PublishAllPorts"):
        raise net.Failure("Use fixed published ports and ordinary bridge networks.")
    original = {}
    for name, settings in networks.items():
        network = net.docker("/networks/" + settings["NetworkID"])
        if network["Driver"] != "bridge" or network["Internal"] or settings.get("Links"):
            raise net.Failure("Strict mode needs ordinary Docker bridges without legacy links.")
        values = {k: settings[k] for k in ("IPAMConfig", "Aliases", "DriverOpts", "GwPriority")
                  if settings.get(k)}
        if name == "bridge":
            values.pop("Aliases", None)
        original[name] = dict(id=network["Id"], settings=values)
    ports = {}
    for port, bindings in (host.get("PortBindings") or {}).items():
        if port.split("/")[-1] not in ("tcp", "udp"):
            raise net.Failure("Only TCP and UDP port publishing is supported.")
        for spec in bindings or []:
            ip = spec.get("HostIp") or "0.0.0.0"
            if (not spec.get("HostPort", "").isdigit() or not 0 < int(spec["HostPort"]) <= 65535
                    or ":" in ip or (ip != "0.0.0.0" and not local(ip))):
                raise net.Failure("Use fixed LAN IPv4 host ports to enable strict startup.")
            ports.setdefault(port, []).append(dict(HostIp=ip, HostPort=spec["HostPort"]))
    if len(ports) > 256:
        raise net.Failure("Too many published ports for the LAN relay.")
    return dict(id=app["id"], original=original, ports=ports,
                network="wl-private-" + secrets.token_hex(8))


def owned(path, plan):
    obj = request("GET", path, missing=True)
    if obj:
        labels = (obj.get("Config", obj).get("Labels") or {})
        if labels.get(OWNER) != plan["id"]:
            raise net.Failure("A Wayline resource name is already in use.")
    return obj


def helper_path(plan):
    return "/containers/" + plan["network"] + "-lan/json"


def stop_helper(plan):
    obj = owned(helper_path(plan), plan)
    if obj:
        request("DELETE", "/containers/" + obj["Id"] + "?force=true", missing=True)


def relay(plan, network):
    if not plan["ports"]:
        return
    name = plan["network"]
    obj = owned(helper_path(plan), plan)
    if not obj:
        source = net.docker("/containers/" + socket.gethostname() + "/json")
        if (source["Config"].get("Labels") or {}).get("io.wayline.gateway") != "true":
            raise net.Failure("Cannot identify the Wayline image.")
        subnet = next(c["Subnet"] for c in network["IPAM"]["Config"] if ":" not in c["Subnet"])
        ipaddress.IPv4Network(subnet)
        ports = [[int(p.split("/")[0]), p.split("/")[1]] for p in plan["ports"]]
        spec = dict(Image=source["Image"], User="65534:65534", WorkingDir="/app",
                    Entrypoint=["python", "/app/lan_relay.py"],
                    Cmd=[name + "-app", subnet, json.dumps(ports)],
                    Labels={OWNER: plan["id"], "io.wayline.gateway": "true"},
                    ExposedPorts={k: {} for k in plan["ports"]},
                    HostConfig=dict(NetworkMode="bridge", ReadonlyRootfs=True, CapDrop=["ALL"],
                                    SecurityOpt=["no-new-privileges:true"], PidsLimit=64,
                                    Sysctls={"net.ipv4.ip_unprivileged_port_start": "0"},
                                    RestartPolicy={"Name": "unless-stopped"}, PortBindings=plan["ports"]))
        request("POST", "/containers/create?name=" + name + "-lan", spec)
        obj = owned(helper_path(plan), plan)
    if not obj["State"]["Running"]:
        request("POST", "/containers/" + obj["Id"] + "/start")
    if name not in obj["NetworkSettings"]["Networks"]:
        request("POST", "/networks/" + network["Id"] + "/connect", {"Container": obj["Id"]})


def current(plan):
    return net.docker("/containers/" + plan["id"] + "/json")["NetworkSettings"]["Networks"]


def enable(plan):
    name = plan["network"]
    network = owned("/networks/" + name, plan)
    if network is None:
        request("POST", "/networks/create", dict(Name=name, Driver="bridge", Internal=True,
                Labels={OWNER: plan["id"]}, Options={OPTION: "isolated"}))
        network = owned("/networks/" + name, plan)
    if not network or not network["Internal"] or network["Options"].get(OPTION) != "isolated":
        raise net.Failure("Docker did not create an isolated network.")
    attached = current(plan)
    if set(attached) - {name} - set(plan["original"]):
        raise net.Failure("The app’s networks changed. Review its Docker settings.")
    if name not in attached:
        request("POST", "/networks/" + network["Id"] + "/connect",
                dict(Container=plan["id"], EndpointConfig={"Aliases": [name+"-app"]}))
    for original, entry in plan["original"].items():
        if original in attached:
            request("POST", "/networks/" + entry["id"] + "/disconnect", dict(Container=plan["id"]))
    if set(current(plan)) != {name}:
        raise net.Failure("Docker could not isolate the application.")
    relay(plan, network)


def restore(plan):
    name = plan["network"]
    network = owned("/networks/" + name, plan)
    attached = current(plan)
    for original, entry in plan["original"].items():
        if original not in attached:
            net.docker("/networks/" + entry["id"])
    stop_helper(plan)
    for original, entry in plan["original"].items():
        if original not in attached:
            request("POST", "/networks/" + entry["id"] + "/connect",
                    dict(Container=plan["id"], EndpointConfig=entry["settings"]))
    if network and name in attached:
        request("POST", "/networks/" + network["Id"] + "/disconnect", dict(Container=plan["id"]))
    if not set(plan["original"]) <= set(current(plan)):
        raise net.Failure("Could not restore all original Docker networks.")
    if network:
        request("DELETE", "/networks/" + network["Id"], missing=True)


def retire(plan):
    """Release only resources belonging to a confirmed deleted container."""
    if request("GET", "/containers/" + plan["id"] + "/json", missing=True) is not None:
        return False
    network = owned("/networks/" + plan["network"], plan)
    stop_helper(plan)
    if network:
        request("DELETE", "/networks/" + network["Id"], missing=True)
    return True


def repair(plan):
    helper = owned(helper_path(plan), plan)
    if not helper or not helper["State"]["Running"] or plan["network"] not in helper["NetworkSettings"]["Networks"]:
        network = owned("/networks/" + plan["network"], plan)
        if not network or not network["Internal"]:
            raise net.Failure("Private network unavailable.")
        relay(plan, network)
