"""Optional local-device recognition. Never accept a browser-supplied device ID."""
import ctypes
import ipaddress
import json
import socket
import sys
import time
from dataclasses import dataclass

from fastapi import HTTPException

import manage


@dataclass(frozen=True)
class Network:
    interface: ipaddress.IPv4Interface
    gateway: ipaddress.IPv4Address
    approve_server: bool
    allow_subnet: bool = False


def load(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if data.get("enabled") is not True:
            return None
        interface = ipaddress.IPv4Interface(data["server_interface"])
        gateway = ipaddress.IPv4Address(data["gateway"])
        allowed = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
        if not any(interface.network.subnet_of(ipaddress.ip_network(n)) for n in allowed):
            return None
        if gateway not in interface.network or gateway == interface.ip:
            return None
        return Network(interface, gateway, data.get("approve_server") is True,
                       data.get("allow_subnet") is True)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None


network = load(manage.HOME / "device-access.json")


def adapter(ip, source):
    if sys.platform != "win32":
        return None
    def address(value):
        return int.from_bytes(socket.inet_aton(str(value)), "little")
    buf = ctypes.create_string_buffer(8)
    size = ctypes.c_ulong(len(buf))
    try:
        result = ctypes.windll.iphlpapi.SendARP(address(ip), address(source), buf, ctypes.byref(size))
    except OSError:
        return None
    mac = buf.raw[:6]
    if result or size.value != 6 or not any(mac) or mac[0] & 1:
        return None
    return mac


def identify(request):
    if not network or not request.client or request.client.host != "127.0.0.1":
        return None
    h = request.headers
    host = h.get("host", "")
    if host not in ("downlink", "downlink.home.arpa"):
        return None
    scheme = h.get("x-forwarded-proto")
    if scheme not in ("http", "https") or h.get("x-forwarded-host") != host:
        return None
    origin = scheme + "://" + host
    if h.get("origin", origin) != origin:
        return None
    if h.get("sec-fetch-site", "same-origin") != "same-origin":
        return None
    # Uvicorn runs with --no-proxy-headers. Require the single hop from Caddy.
    forwarded = h.getlist("x-forwarded-for")
    if len(forwarded) != 1:
        return None
    try:
        ip = ipaddress.IPv4Address(forwarded[0])
    except ValueError:
        return None
    if ip in (ipaddress.IPv4Address("127.0.0.1"), network.interface.ip):
        if network.allow_subnet and network.approve_server:
            return "lan"
        return "server" if network.approve_server else None
    subnet = network.interface.network
    if ip not in subnet or ip in (subnet.network_address, subnet.broadcast_address, network.gateway):
        return None
    if network.allow_subnet:
        return "lan"
    mac = adapter(ip, network.interface.ip)
    if not mac:
        return None
    return manage.digest("downlink-adapter:" + mac.hex())


def query(sql, args=()):
    manage.query("""CREATE TABLE IF NOT EXISTS devices(
        id INTEGER PRIMARY KEY AUTOINCREMENT, adapter TEXT UNIQUE,
        owner TEXT, label TEXT, approved INTEGER)""")
    return manage.query(sql, args)


def approved(identity):
    return identity in ("server", "lan") or bool(identity and query(
        "SELECT 1 FROM devices JOIN keys ON owner=digest WHERE adapter=? AND scope='write'", (identity,)))


def enroll(identity, key, label):
    if not identity or identity in ("server", "lan") or not key:
        raise HTTPException(403, "Use a write key on a directly connected home device.")
    label = label.strip()
    if not 1 <= len(label) <= 48:
        raise HTTPException(422, "Enter a device name up to 48 characters.")
    query("INSERT OR REPLACE INTO devices(adapter,owner,label,approved) VALUES(?,?,?,?)",
          (identity, manage.digest(key), label, int(time.time())))
