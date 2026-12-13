# -*- coding: utf-8 -*-
"""
Pomocné funkce pro torrenty: dotaz na tracker (scrape, HTTP i UDP),
rozpoznání klienta peera podle peer-id a práce s bitovými mapami kusů.
"""

import os
import random
import socket
import struct
import urllib.parse
import urllib.request

# Azureus styl: -XXvvvv-
CLIENTS = {
    "qB": "qBittorrent", "TR": "Transmission", "UT": "µTorrent", "UM": "µTorrent Mac", "UW": "µTorrent Web",
    "LT": "libtorrent", "lt": "libTorrent (rTorrent)", "DE": "Deluge", "AZ": "Vuze", "BI": "BiglyBT",
    "A2": "aria2", "KT": "KTorrent", "BC": "BitComet", "BL": "BitLord", "BT": "BitTorrent",
    "FD": "Free Download Manager", "FW": "FrostWire", "TX": "Tixati", "WW": "WebTorrent",
    "WD": "WebTorrent Desktop", "PI": "PicoTorrent", "XL": "Xunlei", "SD": "Thunder", "TL": "Tribler",
    "HL": "Halite", "LW": "LimeWire", "MG": "MediaGet", "IL": "iLivid", "ZT": "ZipTorrent",
    "FL": "Folx", "BW": "BitWombi", "Bt": "Bitflu", "RT": "Retriever", "SB": "Swiftbit",
    "XC": "Xtorrent", "TT": "TuoTu", "ES": "Electric Sheep", "GS": "GSTorrent", "HN": "Hydranode",
}


def client_name(peer_id):
    """Název klienta z peer-id (aria2 ho vrací URL-kódovaný)."""
    if not peer_id:
        return ""
    try:
        raw = urllib.parse.unquote_to_bytes(peer_id)
    except Exception:
        raw = peer_id.encode("latin-1", "replace")
    s = raw.decode("latin-1")
    if len(s) >= 8 and s[0] == "-" and s[7] == "-":
        code, ver = s[1:3], s[3:7]
        name = CLIENTS.get(code, code)
        if code == "qB" or code in ("TR", "DE", "LT", "lt", "BI", "KT", "WW"):
            digits = [str(int(c, 36)) if c.isalnum() else c for c in ver]
            if code == "TR":
                v = f"{ver[0]}.{ver[1:3].lstrip('0') or '0'}"
            else:
                v = ".".join(digits[:3]).rstrip(".0") or digits[0]
            return f"{name} {v}"
        if code in ("UT", "UM", "UW"):
            return f"{name} {ver[0]}.{ver[1]}.{ver[2]}"
        if code == "A2":
            return f"aria2 {ver[0]}.{ver[1:3].lstrip('0') or '0'}"
        return f"{name} {ver.rstrip('-0')}".strip()
    if s.startswith("A2-"):
        parts = s[3:].split("-")
        return "aria2 " + ".".join(parts[0:3]) if len(parts) >= 3 else "aria2"
    if s.startswith("M") and s[1:2].isdigit():
        return "BitTorrent (Mainline)"
    if s.startswith("exbc"):
        return "BitComet"
    if s.startswith("-SP"):
        return "BitSpirit"
    return "neznámý"


def bitfield_count(hexstr, total):
    """Počet stažených kusů z hex bitové mapy aria2."""
    if not hexstr or not total:
        return 0
    try:
        n = bin(int(hexstr, 16)).count("1")
    except ValueError:
        return 0
    return min(n, total)


def bitfield_bits(hexstr, total):
    """Seznam bool pro každý kus (pro grafický pruh kusů)."""
    if not hexstr or not total:
        return [False] * (total or 0)
    bits = []
    for ch in hexstr:
        v = int(ch, 16)
        bits += [bool(v & 8), bool(v & 4), bool(v & 2), bool(v & 1)]
    return (bits + [False] * total)[:total]


# ------------------------------------------------------------------ scrape

def _bdecode(data):
    from stahovani import bdecode
    return bdecode(data)


def scrape_http(announce, info_hash_hex, timeout=6):
    u = urllib.parse.urlparse(announce)
    head, _sep, last = u.path.rpartition("/")
    if not last.startswith("announce"):
        raise ValueError("tracker nepodporuje scrape")
    path = head + "/" + "scrape" + last[len("announce"):]
    ih = bytes.fromhex(info_hash_hex)
    q = u.query + ("&" if u.query else "") + "info_hash=" + urllib.parse.quote_from_bytes(ih)
    url = urllib.parse.urlunparse(u._replace(path=path, query=q))
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}) if u.hostname in ("127.0.0.1", "localhost")
                                     else urllib.request.ProxyHandler())
    op.addheaders = [("User-Agent", "aria2/1.37.0")]
    with op.open(url, timeout=timeout) as r:
        d = _bdecode(r.read(1024 * 1024))
    if b"failure reason" in d:
        raise ValueError(d[b"failure reason"].decode("utf-8", "replace"))
    f = (d.get(b"files") or {}).get(ih) or next(iter((d.get(b"files") or {}).values()), None)
    if not f:
        raise ValueError("tracker torrent nezná")
    return {"seeds": f.get(b"complete", 0), "peers": f.get(b"incomplete", 0),
            "downloaded": f.get(b"downloaded", 0)}


def scrape_udp(announce, info_hash_hex, timeout=4):
    u = urllib.parse.urlparse(announce)
    addr = (u.hostname, u.port or 80)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        tid = random.getrandbits(32)
        s.sendto(struct.pack(">QII", 0x41727101980, 0, tid), addr)
        data, _ = s.recvfrom(2048)
        action, rtid, conn = struct.unpack(">IIQ", data[:16])
        if action != 0 or rtid != tid:
            raise ValueError("chybná odpověď trackeru")
        tid = random.getrandbits(32)
        s.sendto(struct.pack(">QII", conn, 2, tid) + bytes.fromhex(info_hash_hex), addr)
        data, _ = s.recvfrom(2048)
        action, rtid = struct.unpack(">II", data[:8])
        if action == 3:
            raise ValueError(data[8:].decode("utf-8", "replace"))
        if action != 2 or rtid != tid or len(data) < 20:
            raise ValueError("chybná odpověď trackeru")
        seeds, completed, leech = struct.unpack(">III", data[8:20])
        return {"seeds": seeds, "peers": leech, "downloaded": completed}
    finally:
        s.close()


def scrape(announce, info_hash_hex):
    """Zjistí počty seedů a peerů v roji. Vrací dict nebo vyhodí výjimku se zprávou."""
    scheme = urllib.parse.urlparse(announce).scheme.lower()
    if scheme in ("http", "https"):
        return scrape_http(announce, info_hash_hex)
    if scheme == "udp":
        return scrape_udp(announce, info_hash_hex)
    raise ValueError(f"nepodporovaný tracker ({scheme})")


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def new_gid():
    return os.urandom(8).hex()
