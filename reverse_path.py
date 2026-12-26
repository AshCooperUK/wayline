"""Set reverse-path filtering on the Wayline-created link in an app namespace."""
from pathlib import Path
import socket
import struct
import sys

# Linux UAPI: rtnetlink.h, if_link.h and ip.h. All attributes below are
# 32-bit integers or nests of aligned attributes.
RTM_NEWLINK = 16
NLM_F_REQUEST_ACK = 1 | 4
NLMSG_ERROR = 2
IFLA_AF_SPEC = 26
IFLA_INET_CONF = 1
IPV4_DEVCONF_RP_FILTER = 8
NLA_F_NESTED = 1 << 15
DEV = "wltun0"


def _nest(kind, payload):
    return struct.pack("=HH", 4 + len(payload), kind | NLA_F_NESTED) + payload


def _request(index):
    setting = struct.pack("=HHI", 8, IPV4_DEVCONF_RP_FILTER, 2)
    attrs = _nest(IFLA_AF_SPEC, _nest(socket.AF_INET, _nest(IFLA_INET_CONF, setting)))
    info = struct.pack("=BxHiII", 0, 0, index, 0, 0)
    return struct.pack("=IHHII", 16 + len(info) + len(attrs), RTM_NEWLINK,
                       NLM_F_REQUEST_ACK, 1, 0) + info + attrs


def _set_loose():
    # Docker mounts /proc/sys read-only. Use the per-interface kernel API
    # with existing NET_ADMIN rights, without a writable host mount.
    index = socket.if_nametoindex(DEV)
    with socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, socket.NETLINK_ROUTE) as sock:
        sock.settimeout(2)
        sock.sendto(_request(index), (0, 0))
        reply, sender = sock.recvfrom(4096)
        if sender[0] or len(reply) < 20:
            raise OSError("Invalid routing acknowledgement")
        length, kind, _, seq, _, error = struct.unpack_from("=IHHIIi", reply)
        if not 20 <= length <= len(reply) or kind != NLMSG_ERROR or seq != 1:
            raise OSError("Unexpected routing acknowledgement")
        if error:
            raise OSError(-error, "Kernel refused the interface setting")


def configure(root=Path("/proc/sys/net/ipv4/conf")):
    # Linux uses the larger of the namespace-wide and interface modes.
    # Change only effective strict mode. A marked outbound flow can have
    # a different return interface than an unmarked reverse lookup.
    interface = root / DEV / "rp_filter"
    if max(int((root / "all" / "rp_filter").read_text()), int(interface.read_text())) == 1:
        _set_loose()
        if int(interface.read_text()) != 2:
            raise OSError("Kernel did not apply loose filtering")


if __name__ == "__main__":
    try:
        configure()
    except (OSError, ValueError) as exc:
        sys.exit(f"Cannot configure {DEV} reverse-path filtering: {exc}")
