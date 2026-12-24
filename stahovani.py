# -*- coding: utf-8 -*-
"""
Stahovací jádro Stahovače.

Každá položka fronty běží ve vlastním vlákně (Task). Task nejdřív zjistí, jak odkaz
stáhnout (resolve → Plan), a potom ho stáhne:
  • yt-dlp      – videa a audio z ~1800 webů (iPrima, ČT, STVR, YouTube…)
  • aria2c      – přímé soubory (více spojení, navazování), torrenty a magnet odkazy
  • vestavěný   – přímé soubory bez aria2c (navazování přes .part)
  • hostingy    – Webshare (přihlášení), Google Drive, Dropbox, OneDrive, pCloud,
                  MediaFire, Mega (megatools)
  • rclone      – vlastní cloudová úložiště s přihlášením (Google Drive, OneDrive, Mega…)
Po stažení umí rozbalit archivy (7z, nebo vestavěně zip/tar).
"""

import hashlib
import html
import http.cookiejar
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

from PyQt6.QtCore import QThread, pyqtSignal

import torrenty as T
import torrent_lt as LT
import ct_resolver as CT

UA = ("Mozilla/5.0 (X11; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0")
CHUNK = 256 * 1024

# Globální limity rychlosti (nastavuje hlavní okno, platí hned). Celkový limit se dělí
# mezi běžící úlohy; "n_dl" / "n_ul" vrací jejich počet.
LIMITS = {"dl": "", "ul": "", "n_dl": lambda: 1, "n_ul": lambda: 1}


# Torrenty „souvisle“: aria2 striktní pořadí kusů neumí, držíme proto okno priority těsně před
# prvním chybějícím kusem (--bt-prioritize-piece=head=…), které se posouvá s postupem stahování.
SEQ = {"pieces": False}
SEQ_WINDOW = 96 << 20
SEQ_STEP = 128 << 20


def seq_head(bitfield_hex, num_pieces, piece_len, files, window=SEQ_WINDOW, step=SEQ_STEP):
    """Velikost „head“ (B od začátku souboru) pro bt-prioritize-piece; None = není co řídit."""
    if not num_pieces or not piece_len:
        return None
    bits = T.bitfield_bits(bitfield_hex, num_pieces)
    try:
        first = bits.index(False)
    except ValueError:
        return None                                    # všechny kusy máme
    off = first * piece_len
    pos, in_file = 0, off
    for f in sorted(files, key=lambda f: f["index"]):
        if off < pos + f["length"]:
            in_file = off - pos
            break
        pos += f["length"]
    head = in_file + window
    return int(-(-head // step) * step)               # zaokrouhleno nahoru → méně přenastavování


def limit_bytes(kind="dl"):
    """Aktuální limit pro jednu úlohu v B/s (0 = bez omezení)."""
    total = parse_rate(LIMITS.get(kind, ""))
    if total <= 0:
        return 0
    try:
        n = max(1, int(LIMITS["n_" + kind]()))
    except Exception:
        n = 1
    return max(1024, total // n)


class Stopped(Exception):
    pass


class DownloadError(Exception):
    pass


# ------------------------------------------------------------------ pomocné

def host_of(url):
    h = url.split("://", 1)[-1].split("/", 1)[0].split("@")[-1].split(":")[0].lower()
    return h[4:] if h.startswith("www.") else h


def domain_match(host, domains):
    return any(host == d or host.endswith("." + d) for d in domains)


def human(n):
    if n is None or n < 0:
        return ""
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if n < 1024 or unit == "TiB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def parse_rate(rate):
    """'5M' → bajty/s (0 = bez limitu)."""
    m = re.fullmatch(r"\s*([\d.]+)\s*([kKmMgG]?)\w*(?:/s)?\s*", (rate or "").replace(",", "."))
    if not m:
        return 0
    return int(float(m.group(1)) * {"": 1, "k": 1024, "m": 1024 ** 2, "g": 1024 ** 3}[m.group(2).lower()])


def safe_name(name):
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name).strip(" .")
    return name[:200] or "soubor"


def make_opener(acc=None, cookiefile=None):
    """urllib opener s cookies a případně HTTP Basic přihlášením."""
    jar = http.cookiejar.MozillaCookieJar()
    if cookiefile and os.path.isfile(cookiefile):
        try:
            jar.load(cookiefile, ignore_discard=True, ignore_expires=True)
        except Exception:
            pass
    if acc and acc.get("mode") == "browser":
        # cookies z prohlížeče – přes yt-dlp (umí Firefox, Chrome, Edge… včetně dešifrování)
        try:
            from yt_dlp.cookies import extract_cookies_from_browser
            for c in extract_cookies_from_browser(acc.get("browser") or "firefox"):
                jar.set_cookie(c)
        except Exception:
            pass
    handlers = [urllib.request.HTTPCookieProcessor(jar)]
    if acc and acc.get("mode") == "password" and acc.get("user"):
        pm = urllib.request.HTTPPasswordMgrWithDefaultRealm()
        for d in acc.get("domains") or []:
            pm.add_password(None, "https://" + d, acc["user"], acc.get("password", ""))
            pm.add_password(None, "http://" + d, acc["user"], acc.get("password", ""))
        handlers.append(urllib.request.HTTPBasicAuthHandler(pm))
    op = urllib.request.build_opener(*handlers)
    op.addheaders = [("User-Agent", UA), ("Accept-Language", "cs,sk;q=0.8,en;q=0.6")]
    op.jar = jar
    return op


def http_get(opener, url, data=None, headers=None, timeout=30, limit=None):
    if isinstance(data, dict):
        data = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(url, data=data, headers=headers or {})
    with opener.open(req, timeout=timeout) as r:
        body = r.read(limit) if limit else r.read()
        return r.geturl(), r.headers, body


def filename_from(headers, url):
    cd = headers.get("Content-Disposition", "") if headers else ""
    m = re.search(r"filename\*\s*=\s*(?:UTF-8|utf-8)''([^;]+)", cd)
    if m:
        return safe_name(urllib.parse.unquote(m.group(1).strip('" ')))
    m = re.search(r'filename\s*=\s*"?([^";]+)"?', cd)
    if m:
        raw = m.group(1).strip()
        try:
            raw = raw.encode("latin-1").decode("utf-8")
        except Exception:
            pass
        return safe_name(raw)
    path = urllib.parse.urlparse(url).path
    return safe_name(urllib.parse.unquote(os.path.basename(path)) or host_of(url))


def probe(opener, url):
    """Zjistí, jestli odkaz vede na soubor, nebo na HTML stránku."""
    try:
        req = urllib.request.Request(url, method="HEAD")
        with opener.open(req, timeout=20) as r:
            h, final = r.headers, r.geturl()
    except Exception:
        req = urllib.request.Request(url, headers={"Range": "bytes=0-0"})
        with opener.open(req, timeout=20) as r:
            h, final = r.headers, r.geturl()
    ctype = (h.get("Content-Type") or "").split(";")[0].strip().lower()
    attach = "attachment" in (h.get("Content-Disposition") or "").lower()
    is_html = ctype in ("text/html", "application/xhtml+xml") and not attach
    size = h.get("Content-Length")
    return {"url": final, "html": is_html, "type": ctype,
            "size": int(size) if size and size.isdigit() else None,
            "name": filename_from(h, final)}


FILE_EXT = re.compile(
    r"\.(zip|rar|7z|tar|gz|tgz|bz2|xz|zst|iso|img|dmg|exe|msi|apk|deb|rpm|appimage|pdf|epub|mobi|"
    r"docx?|xlsx?|pptx?|odt|ods|csv|txt|mp4|mkv|avi|mov|wmv|webm|m4v|ts|mp3|flac|wav|ogg|opus|m4a|"
    r"aac|jpe?g|png|gif|webp|svg|bin|jar|torrent|part\d+\.rar|r\d\d|\d{3})(\?.*)?$", re.I)


def looks_like_file(url):
    return bool(FILE_EXT.search(urllib.parse.urlparse(url).path))


def extract_links(page_url, opener=None):
    """Najde odkazy na stránce (pro „Odkazy ze stránky“)."""
    opener = opener or make_opener()
    final, _h, body = http_get(opener, page_url, timeout=30, limit=8 * 1024 * 1024)
    text = body.decode("utf-8", "replace")
    found = []
    for m in re.finditer(r'''(?:href|src|data-src|data-url)\s*=\s*["']([^"'#][^"']*)["']''', text, re.I):
        found.append(urllib.parse.urljoin(final, html.unescape(m.group(1).strip())))
    for m in re.finditer(r'https?://[^\s"\'<>()]+', text):
        found.append(html.unescape(m.group(0)).rstrip(".,;"))
    for m in re.finditer(r'magnet:\?[^\s"\'<>]+', text):
        found.append(html.unescape(m.group(0)))
    seen, out = set(), []
    for u in found:
        if not u.startswith(("http://", "https://", "magnet:")) or u in seen:
            continue
        if re.search(r"\.(css|js|woff2?|ttf|ico)(\?|$)", u, re.I):
            continue
        seen.add(u)
        out.append(u)
    return out


# ------------------------------------------------------------------ torrenty

def bdecode(data):
    """Minimální bencode dekodér (pro .torrent soubory)."""
    def dec(i):
        c = data[i:i + 1]
        if c == b"i":
            j = data.index(b"e", i)
            return int(data[i + 1:j]), j + 1
        if c == b"l":
            i, out = i + 1, []
            while data[i:i + 1] != b"e":
                v, i = dec(i)
                out.append(v)
            return out, i + 1
        if c == b"d":
            i, out = i + 1, {}
            while data[i:i + 1] != b"e":
                k, i = dec(i)
                v, i = dec(i)
                out[k] = v
            return out, i + 1
        j = data.index(b":", i)
        n = int(data[i:j])
        return data[j + 1:j + 1 + n], j + 1 + n
    v, _ = dec(0)
    return v


def torrent_info(data):
    """Název, velikost, privátní příznak a trackery z .torrent souboru."""
    try:
        meta = bdecode(data)
        info = meta[b"info"]
    except Exception:
        raise DownloadError("Soubor není platný torrent")
    raw = info.get(b"name.utf-8") or info.get(b"name") or b"torrent"
    name = raw.decode("utf-8", "replace")
    if b"length" in info:
        size = info[b"length"]
    else:
        size = sum(f.get(b"length", 0) for f in info.get(b"files", []))
    trackers = []
    if meta.get(b"announce"):
        trackers.append(meta[b"announce"].decode("utf-8", "replace"))
    for tier in meta.get(b"announce-list", []) or []:
        for t in tier:
            t = t.decode("utf-8", "replace")
            if t not in trackers:
                trackers.append(t)
    return {"name": name, "size": size, "private": info.get(b"private") == 1,
            "files": len(info.get(b"files", [])) or 1, "trackers": trackers}


def torrent_cache_dir():
    d = os.path.join(tempfile.gettempdir(), "stahovac-torrenty")
    os.makedirs(d, exist_ok=True)
    return d


def torrent_state_dir():
    """Trvalá složka pro stav torrentů (navazování, uzly DHT) – přežije restart počítače."""
    if os.name == "nt":
        base = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "stahovac")
    else:
        base = os.path.join(os.environ.get("XDG_DATA_HOME", os.path.join(os.path.expanduser("~"), ".local", "share")),
                            "stahovac")
    d = os.path.join(base, "torrenty")
    os.makedirs(d, exist_ok=True)
    return d


# ------------------------------------------------------------------ md5-crypt (Webshare)

_ITOA64 = "./0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"


def md5_crypt(password, salt, magic="$1$"):
    """Klasický unixový MD5-crypt ($1$), potřebný pro přihlášení k Webshare."""
    pw = password.encode("utf-8")
    if salt.startswith(magic):
        salt = salt[len(magic):]
    salt = salt.split("$", 1)[0][:8].encode("utf-8")
    mg = magic.encode()
    ctx = hashlib.md5(pw + mg + salt)
    final = hashlib.md5(pw + salt + pw).digest()
    pl = len(pw)
    while pl > 0:
        ctx.update(final[:min(16, pl)])
        pl -= 16
    i = len(pw)
    while i:
        ctx.update(b"\x00" if i & 1 else pw[:1])
        i >>= 1
    final = ctx.digest()
    for i in range(1000):
        c = hashlib.md5()
        c.update(pw if i & 1 else final)
        if i % 3:
            c.update(salt)
        if i % 7:
            c.update(pw)
        c.update(final if i & 1 else pw)
        final = c.digest()

    def to64(v, n):
        s = ""
        while n > 0:
            s += _ITOA64[v & 0x3F]
            v >>= 6
            n -= 1
        return s
    f = final
    out = (to64((f[0] << 16) | (f[6] << 8) | f[12], 4) + to64((f[1] << 16) | (f[7] << 8) | f[13], 4) +
           to64((f[2] << 16) | (f[8] << 8) | f[14], 4) + to64((f[3] << 16) | (f[9] << 8) | f[15], 4) +
           to64((f[4] << 16) | (f[10] << 8) | f[5], 4) + to64(f[11], 2))
    return magic + salt.decode() + "$" + out


# ------------------------------------------------------------------ hostingy

class Plan:
    """Jak stáhnout: kind = 'http' | 'process'."""

    def __init__(self, kind, **kw):
        self.kind = kind
        self.url = kw.get("url")
        self.filename = kw.get("filename")
        self.headers = kw.get("headers") or {}
        self.opener = kw.get("opener")
        self.cmd = kw.get("cmd")
        self.parser = kw.get("parser")
        self.title = kw.get("title")
        self.cookiefile = kw.get("cookiefile")
        self.auth = kw.get("auth")          # (user, password) pro aria2c
        self.extractable = kw.get("extractable", True)
        self.conns = kw.get("conns")        # max. spojení (hostingy zdarma často jen 1)
        self.hls = kw.get("hls", False)     # proud .m3u8 → stáhnout přes yt-dlp


_ws_tokens = {}
_ws_lock = threading.Lock()


def _ws_call(opener, op, data):
    _u, _h, body = http_get(opener, f"https://webshare.cz/api/{op}/", data=data,
                            headers={"Accept": "text/xml; charset=UTF-8"})
    root = ET.fromstring(body)
    if (root.findtext("status") or "") != "OK":
        raise DownloadError(f"Webshare: {root.findtext('message') or root.findtext('code') or 'chyba'}")
    return root


def resolve_webshare(task, url):
    m = re.search(r"/file/([A-Za-z0-9]+)", url) or re.search(r"[?&]ident=([A-Za-z0-9]+)", url)
    if not m:
        raise DownloadError("Webshare: v odkazu chybí identifikátor souboru")
    ident = m.group(1)
    op = make_opener()
    acc = task.account("webshare")
    token = ""
    if acc and acc.get("mode") == "password" and acc.get("user"):
        user, pw = acc["user"], acc.get("password", "")
        with _ws_lock:
            token = _ws_tokens.get(user, "")
            if not token:
                salt = _ws_call(op, "salt", {"username_or_email": user}).findtext("salt") or ""
                hashed = hashlib.sha1(md5_crypt(pw, salt).encode()).hexdigest()
                digest = hashlib.md5(f"{user}:Webshare:{pw}".encode()).hexdigest()
                token = _ws_call(op, "login", {"username_or_email": user, "password": hashed,
                                               "digest": digest, "keep_logged_in": 1}).findtext("token")
                _ws_tokens[user] = token or ""
                task.log.emit("Webshare: přihlášeno\n")
    try:
        info = _ws_call(op, "file_info", {"ident": ident, "wst": token})
        name = info.findtext("name")
    except Exception:
        name = None
    link = _ws_call(op, "file_link", {"ident": ident, "wst": token,
                                      "download_type": "file_download"}).findtext("link")
    if not link:
        raise DownloadError("Webshare nevrátil odkaz ke stažení")
    return Plan("http", url=link, filename=safe_name(name) if name else None, title=name)


def resolve_gdrive(task, url):
    if "/folders/" in url or "/drive/folders" in url:
        raise DownloadError("Složky Google Drive: přidejte účet v menu Úložiště (rclone) "
                            "nebo stáhněte jednotlivé soubory")
    m = (re.search(r"/file/d/([\w-]+)", url) or re.search(r"[?&]id=([\w-]+)", url) or
         re.search(r"/d/([\w-]+)", url))
    if not m:
        raise DownloadError("Google Drive: v odkazu chybí ID souboru")
    fid = m.group(1)
    if "docs.google.com/document" in url:
        return Plan("http", url=f"https://docs.google.com/document/d/{fid}/export?format=docx")
    if "docs.google.com/spreadsheets" in url:
        return Plan("http", url=f"https://docs.google.com/spreadsheets/d/{fid}/export?format=xlsx")
    if "docs.google.com/presentation" in url:
        return Plan("http", url=f"https://docs.google.com/presentation/d/{fid}/export/pptx")
    op = make_opener()
    dl = f"https://drive.usercontent.google.com/download?id={fid}&export=download&confirm=t"
    try:
        final, h, body = http_get(op, dl, headers={"Range": "bytes=0-2047"}, limit=4096)
        if "text/html" in (h.get("Content-Type") or ""):
            page = body.decode("utf-8", "replace")
            form = re.search(r'action="([^"]+)"', page)
            if form:
                params = dict(re.findall(r'name="([^"]+)" value="([^"]*)"', page))
                dl = html.unescape(form.group(1)) + "?" + urllib.parse.urlencode(params)
            elif "ServiceLogin" in page or "accounts.google" in page:
                raise DownloadError("Google Drive: soubor není veřejně sdílený")
    except DownloadError:
        raise
    except Exception:
        pass
    return Plan("http", url=dl, opener=op)


def resolve_dropbox(task, url):
    u = urllib.parse.urlparse(url)
    q = dict(urllib.parse.parse_qsl(u.query))
    q["dl"] = "1"
    return Plan("http", url=urllib.parse.urlunparse(u._replace(query=urllib.parse.urlencode(q))))


def resolve_onedrive(task, url):
    host = host_of(url)
    if "sharepoint.com" in host:
        sep = "&" if "?" in url else "?"
        return Plan("http", url=url + sep + "download=1")
    import base64
    enc = base64.urlsafe_b64encode(url.encode()).decode().rstrip("=")
    return Plan("http", url=f"https://api.onedrive.com/v1.0/shares/u!{enc}/root/content")


def resolve_pcloud(task, url):
    code = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query)).get("code")
    if not code:
        raise DownloadError("pCloud: v odkazu chybí parametr code")
    op = make_opener()
    last = "neznámá chyba"
    for api in ("https://eapi.pcloud.com", "https://api.pcloud.com"):
        try:
            _u, _h, body = http_get(op, f"{api}/getpublinkdownload?code={code}&forcedownload=1")
            d = json.loads(body)
            if d.get("result") == 0 and d.get("hosts"):
                return Plan("http", url="https://" + d["hosts"][0] + d["path"])
            last = d.get("error", last)
        except Exception as e:
            last = str(e)
    raise DownloadError(f"pCloud: {last} (složky stáhněte přes Úložiště/rclone)")


def resolve_mediafire(task, url):
    op = make_opener()
    _f, _h, body = http_get(op, url)
    page = body.decode("utf-8", "replace")
    m = (re.search(r'href="(https?://download[^"]+)"', page) or
         re.search(r'"(https?://download\d+\.mediafire\.com/[^"]+)"', page))
    if not m:
        raise DownloadError("MediaFire: odkaz ke stažení nenalezen (soubor smazán?)")
    return Plan("http", url=html.unescape(m.group(1)), opener=op)


def resolve_mega(task, url):
    megadl = task.tools.get("megadl")
    if not megadl:
        raise DownloadError("Pro Mega je potřeba megatools (Fedora: sudo dnf install megatools, "
                            "Debian: sudo apt install megatools)")
    os.makedirs(task.opts["outdir"], exist_ok=True)
    lim = limit_bytes("dl")
    speed = ["--limit-speed", str(max(1, lim // 1024))] if lim else []
    return Plan("process", cmd=[megadl, "--path", task.opts["outdir"], *speed, url], parser="mega",
                extractable=False)


# název, domény, resolver, barva odznaku
HOSTERS = [
    ("Webshare", ["webshare.cz"], resolve_webshare, "#f39c12"),
    ("GDrive", ["drive.google.com", "docs.google.com", "drive.usercontent.google.com"],
     resolve_gdrive, "#1fa463"),
    ("Dropbox", ["dropbox.com", "dropboxusercontent.com"], resolve_dropbox, "#0061fe"),
    ("OneDrive", ["1drv.ms", "onedrive.live.com", "sharepoint.com"], resolve_onedrive, "#0f78d4"),
    ("pCloud", ["pcloud.link", "pcloud.com", "u.pcloud.link", "e.pcloud.link"], resolve_pcloud, "#17bed0"),
    ("MediaFire", ["mediafire.com"], resolve_mediafire, "#1299f3"),
    ("Mega", ["mega.nz", "mega.co.nz", "mega.io"], resolve_mega, "#d9272e"),
]
import hostingy as _H                              # noqa: E402  (Fastshare, Datoid, Hellspy, …)
HOSTERS += [(n, ds, fn, c) for n, ds, fn, c, _k in _H.EXTRA]
HOSTER_DOMAINS = [d for _n, ds, _r, _c in HOSTERS for d in ds]


def find_hoster(url):
    h = host_of(url)
    for name, doms, fn, color in HOSTERS:
        if domain_match(h, doms):
            return name, fn, color
    return None


# ------------------------------------------------------------------ úloha (vlákno)

ARIA2_ERRORS = {
    1: "Neznámá chyba při stahování", 2: "Vypršel časový limit spojení",
    3: "Soubor nebyl nalezen (404)", 4: "Soubor nebyl nalezen (404)",
    5: "Stahování bylo příliš pomalé", 6: "Chyba sítě", 9: "Nedostatek místa na disku",
    13: "Soubor už existuje", 15: "Soubor nelze otevřít pro zápis", 16: "Soubor nelze vytvořit",
    18: "Nelze vytvořit složku", 19: "Nelze přeložit adresu serveru (DNS)",
    22: "Server vrátil chybnou odpověď", 24: "Je potřeba přihlášení (401/403)",
    26: "Torrent / metalink je poškozený", 28: "Chybný odkaz",
}

ARCHIVE = re.compile(r"\.(zip|rar|7z|tar|tar\.gz|tgz|tar\.bz2|tbz2|tar\.xz|txz)$", re.I)


class Task(QThread):
    progress = pyqtSignal(int, float, str, str, str)   # id, %, rychlost, zbývá, velikost
    titled = pyqtSignal(int, str, str)                 # id, název, typ
    status = pyqtSignal(int, str)
    log = pyqtSignal(str)
    finished_item = pyqtSignal(int, str, str)          # id, výsledek, zpráva
    details = pyqtSignal(int, dict)                    # id, podrobnosti (torrent: peery, soubory…)
    captcha = pyqtSignal(int, bytes, str, str)         # id, obrázek, hosting, název souboru

    def __init__(self, item, env, parent=None):
        super().__init__(parent)
        self.iid = item["id"]
        self.url = item["url"]
        self.opts = dict(item["opts"])
        self.extra = dict(item.get("extra") or {})
        self.env = env
        self.tools = env["tools"]
        self.proc = None
        self._stop = False
        self._last_emit = 0
        self.saved_path = None
        self._cap_event = threading.Event()
        self._cap_answer = None

    # --- captcha: obrázek ukáže hlavní okno, uživatel kód opíše
    def ask_captcha(self, image, hoster, name=""):
        """Zablokuje vlákno, dokud uživatel kód neopíše (vrací text), nebo nezruší (None)."""
        self._cap_event.clear()
        self._cap_answer = None
        self.status.emit(self.iid, "Čeká na kód")
        self.captcha.emit(self.iid, bytes(image), hoster, name)
        waited = 0
        while not self._cap_event.wait(0.3):
            waited += 0.3
            if self._stop:
                raise Stopped()
            if waited > 900:
                raise DownloadError(f"{hoster}: kód z obrázku nebyl opsán včas")
        if self._stop:
            raise Stopped()
        self.status.emit(self.iid, "Zjišťuji…")
        return self._cap_answer

    def captcha_answer(self, text):
        self._cap_answer = text
        self._cap_event.set()

    # --- ovládání
    def stop(self):
        self._stop = True
        self._cap_event.set()
        p = self.proc
        if p and p.poll() is None:
            try:
                p.terminate()
                try:
                    p.wait(3)
                except Exception:
                    p.kill()
            except Exception:
                pass

    def check(self):
        if self._stop:
            raise Stopped()

    def account(self, key_or_url):
        return self.env["account"](key_or_url)

    # --- hlavní běh
    def run(self):
        try:
            self.status.emit(self.iid, "Zjišťuji…")
            plan = self.resolve()
            self.check()
            self.status.emit(self.iid, "Stahuje")
            if plan.kind == "http":
                self.download_http(plan)
            elif plan.kind == "torrent":
                self.run_torrent(plan)
            elif plan.kind == "lt":
                p = plan.lt
                LT.run(self, p["src"], p["path"], p["info"], p["private"], p["seed"], p["out"], p["select"],
                       lambda: (limit_bytes("dl"), limit_bytes("ul")), bool(SEQ.get("pieces")), human,
                       lambda *a: self.emit_progress(*a, force=True), Stopped, DownloadError,
                       os.path.join(torrent_state_dir(), "libtorrent"))
            else:
                self.run_process(plan.cmd, plan.parser)
            self.check()
            if self.opts.get("extract") and plan.extractable and self.saved_path:
                self.extract(self.saved_path)
            self.finished_item.emit(self.iid, "Hotovo", self.saved_path or "")
        except Stopped:
            if getattr(self, "seeding", False):
                self.finished_item.emit(self.iid, "Hotovo", self.saved_path or "")
            else:
                self.finished_item.emit(self.iid, "Zastaveno", "")
        except Exception as e:
            msg = str(e) or e.__class__.__name__
            if isinstance(e, urllib.error.HTTPError):
                msg = f"HTTP {e.code} {e.reason}"
            self.log.emit(f"✖ {msg}\n")
            self.finished_item.emit(self.iid, "Chyba", msg)

    # --- rozhodnutí, čím stahovat
    def resolve(self):
        url, method = self.url, self.opts.get("method", "Automaticky")
        if url.startswith("rclone:"):
            return self.plan_rclone(url[7:])
        if url.startswith("magnet:"):
            return self.plan_torrent(url)
        if os.path.isfile(url) and url.lower().endswith(".torrent"):
            return self.plan_torrent(url, path=url)
        if urllib.parse.urlparse(url).path.lower().endswith(".torrent") and method != "Video (yt-dlp)":
            return self.plan_torrent_url(url)
        if method == "Video (yt-dlp)":
            return self.plan_ytdlp()
        if method == "Soubor (přímý odkaz)":
            return self.plan_file(Plan("http", url=url, opener=self.site_opener(url)))
        hz = find_hoster(url)
        if hz:
            name, fn, _c = hz
            self.titled.emit(self.iid, "", name)
            self.log.emit(f"\n━━━ {url}\n{name}: zjišťuji odkaz ke stažení…\n")
            self._logged = True
            plan = fn(self, url)
            if plan.title:
                self.titled.emit(self.iid, plan.title, name)
            if plan.hls:
                self.url = plan.url
                return self.plan_ytdlp(generic=True)
            return self.plan_file(plan)
        if domain_match(host_of(url), self.env["media_domains"]):
            return self.plan_ytdlp()
        if looks_like_file(url):
            return self.plan_file(Plan("http", url=url, opener=self.site_opener(url)))
        # neznámý web: soubor, nebo stránka s videem?
        op = self.site_opener(url)
        try:
            info = probe(op, url)
        except Exception as e:
            self.log.emit(f"Nelze zjistit typ odkazu ({e}), zkouším yt-dlp\n")
            return self.plan_ytdlp()
        if info["type"] in ("application/x-bittorrent", "application/x-torrent") or \
                info["name"].lower().endswith(".torrent"):
            return self.plan_torrent_url(info["url"], op)
        if not info["html"]:
            self.titled.emit(self.iid, info["name"], "Soubor")
            return self.plan_file(Plan("http", url=info["url"], opener=op, filename=info["name"]))
        if re.search(r"torrent|download\.php|dl\.php|/download|getfile", url, re.I):
            raise DownloadError("Odkaz vrátil webovou stránku místo souboru – nejspíš chybí přihlášení "
                                "(např. na torrent trackeru). V Účtech přidejte web s cookies z prohlížeče, "
                                "nebo soubor stáhněte ručně a přetáhněte do okna.")
        return self.plan_ytdlp(generic=True)

    def site_opener(self, url):
        acc = self.account(url) or {}
        op = make_opener(acc, acc.get("cookiefile") if acc.get("mode") == "file" else None)
        if acc.get("mode") in ("browser", "file") and not len(op.jar):
            how = (f"z prohlížeče {acc.get('browser')} (potřeba Python modul yt-dlp a zavřený prohlížeč)"
                   if acc.get("mode") == "browser" else "ze souboru cookies.txt")
            self.log.emit(f"⚠ Nepodařilo se načíst cookies {how}\n")
        return op

    def plan_ytdlp(self, generic=False):
        base = self.tools.get("ytdlp")
        if not base:
            raise DownloadError("yt-dlp není nainstalovaný (pip install -U yt-dlp)")
        self._ct_title = None
        if CT.is_ct(self.url):
            try:
                self.log.emit("ČT: obcházím yt-dlp extraktor (stream API)\n")
                self.url, self._ct_title = CT.resolve(self.url, self.log.emit)
            except CT.CTError as e:
                raise DownloadError(str(e))
        self.titled.emit(self.iid, self._ct_title or "", "Video")
        args = self.env["ytdlp_args"](self.url, self.opts, self.account(self.url) or {})
        self.generic = generic
        cmd = base + args
        if self._ct_title and len(cmd) >= 2 and cmd[-2] == "--":
            # -o musí být PŘED "--" (za ním by se bral jako odkaz); jinak by soubor dostal název „get“
            cmd[-2:-2] = ["-o", safe_name(self._ct_title).replace("%", "%%") + ".%(ext)s"]
        self.log.emit(f"\n━━━ {self.url}\n$ {self.env['masked'](cmd)}\n")
        return Plan("process", cmd=cmd, parser="ytdlp", extractable=False)

    def plan_file(self, plan):
        """Přímý soubor: aria2c (rychlejší), jinak vestavěný stahovač."""
        if plan.kind != "http":
            return plan
        if self.tools.get("aria2c") and self.opts.get("aria2", True):
            return self.plan_aria2(plan.url, plan=plan)
        return plan

    def plan_aria2(self, url, torrent=False, plan=None):
        a = self.tools.get("aria2c")
        if not a:
            if torrent:
                raise DownloadError("Torrenty a magnet odkazy potřebují aria2 "
                                    "(Fedora: sudo dnf install aria2)")
            return plan
        out = self.opts["outdir"]
        os.makedirs(out, exist_ok=True)
        n = str(max(1, min(16, int(self.opts.get("connections", 8) or 8))))
        if plan is not None and plan.conns:
            n = str(plan.conns)
        cmd = [a, "-d", out, "-c", "--file-allocation=none", "--summary-interval=1",
               "--console-log-level=notice", "--download-result=hide", "--show-console-readout=false",
               "--enable-color=false",
               "--content-disposition-default-utf8=true", "--max-tries=5", "--retry-wait=3",
               f"--user-agent={UA}", "--auto-file-renaming=false", "--allow-overwrite=false"]
        if torrent:
            cmd += ["--seed-time=0", "--bt-save-metadata=false", "--follow-torrent=mem"]
            self.titled.emit(self.iid, "", "Torrent")
        else:
            cmd += ["-x", n, "-s", n, "-k", "1M", "--follow-torrent=false", "--follow-metalink=false"]
        lim = limit_bytes("dl")
        if lim:
            cmd.append(f"--max-download-limit={lim}")
        if plan:
            if plan.filename:
                cmd += ["-o", plan.filename]
            for k, v in plan.headers.items():
                cmd.append(f"--header={k}: {v}")
            if plan.opener is not None and len(plan.opener.jar):
                fd, cf = tempfile.mkstemp(prefix="stahovac-cookies-", suffix=".txt")
                os.close(fd)
                far = int(time.time()) + 30 * 86400
                for c in plan.opener.jar:          # relační cookies (bez data) by aria2 zahodil
                    if not c.expires:
                        c.expires = far
                plan.opener.jar.save(cf, ignore_discard=True, ignore_expires=True)
                self.cookie_tmp = cf
                cmd.append(f"--load-cookies={cf}")
            acc = self.account(url) or {}
            if acc.get("mode") == "password" and acc.get("user") and not find_hoster(self.url):
                cmd += [f"--http-user={acc['user']}", f"--http-passwd={acc.get('password', '')}"]
        cmd.append(url)
        if not getattr(self, "_logged", False):
            self.log.emit(f"\n━━━ {self.url}\n")
            self._logged = True
        self.log.emit("aria2c: stahuji…\n")
        return Plan("process", cmd=cmd, parser="aria2", extractable=not torrent)

    def plan_torrent_url(self, url, opener=None):
        """Stáhne .torrent (s přihlášením k trackeru) a předá ho aria2c."""
        op = opener or self.site_opener(url)
        if not getattr(self, "_logged", False):
            self.log.emit(f"\n━━━ {self.url}\n")
            self._logged = True
        self.log.emit("Stahuji .torrent soubor…\n")
        try:
            _f, h, body = http_get(op, url, timeout=40, limit=50 * 1024 * 1024)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise DownloadError(f"Tracker odmítl přístup (HTTP {e.code}) – v Účtech přidejte web "
                                    "trackeru s cookies z prohlížeče")
            raise
        if not body.startswith(b"d"):
            if b"<html" in body[:2000].lower() or "html" in (h.get("Content-Type") or ""):
                raise DownloadError("Tracker vrátil webovou stránku místo torrentu – nejspíš chybí "
                                    "přihlášení. V Účtech přidejte web trackeru (cookies z prohlížeče).")
            raise DownloadError("Stažený soubor není torrent")
        info = torrent_info(body)
        path = os.path.join(torrent_cache_dir(), safe_name(info["name"])[:80] + ".torrent")
        with open(path, "wb") as f:
            f.write(body)
        return self.plan_torrent(url, path=path, info=info)

    def plan_torrent(self, src, path=None, info=None):
        engine = self.opts.get("torrent_engine", "auto")
        use_lt = LT.available() and engine != "aria2"
        if engine == "libtorrent" and not LT.available():
            self.log.emit("⚠ libtorrent není nainstalovaný – torrent stahuji přes aria2 "
                          "(Fedora: sudo dnf install python3-libtorrent)\n")
        a = self.tools.get("aria2c")
        if not a and not use_lt:
            raise DownloadError("Torrenty a magnet odkazy potřebují libtorrent nebo aria2 "
                                "(Fedora: sudo dnf install python3-libtorrent aria2)")
        out = self.opts["outdir"]
        os.makedirs(out, exist_ok=True)
        if path and info is None:
            with open(path, "rb") as f:
                info = torrent_info(f.read())
        private = bool(info and info["private"])
        if info:
            self.titled.emit(self.iid, info["name"], "Privátní torrent" if private else "Torrent")
            self.emit_progress(0, "", "", human(info["size"]), force=True)
        else:
            dn = dict(urllib.parse.parse_qsl(src.split("?", 1)[-1])).get("dn")
            self.titled.emit(self.iid, dn or "", "Torrent")
        if not getattr(self, "_logged", False):
            self.log.emit(f"\n━━━ {self.url}\n")
            self._logged = True
        if info:
            self.log.emit(f"Torrent: {info['name']} · {human(info['size'])} · souborů {info['files']}"
                          + (" · PRIVÁTNÍ (DHT a PEX vypnuté)" if private else "") + "\n")
        seed = self.opts.get("seed_private", True) if private else self.opts.get("seed_public", False)
        if use_lt:
            self.is_torrent = True
            self.private = private
            self.tinfo = info or {}
            self.seed_enabled = bool(seed)
            plan = Plan("lt", extractable=True)
            plan.lt = dict(src=src, path=path, info=info, private=private, seed=bool(seed), out=out,
                           select=self.extra.get("select"))
            return plan
        # pozor: bez prohlížečového User-Agenta – privátní trackery ho odmítají
        port, secret, gid = T.free_port(), T.new_gid() + T.new_gid(), T.new_gid()
        cmd = [a, "-d", out, "-c", "--file-allocation=none", "--summary-interval=0",
               "--console-log-level=notice", "--download-result=hide", "--show-console-readout=false",
               "--enable-color=false", "--bt-save-metadata=false", "--follow-torrent=mem",
               "--auto-file-renaming=false", "--bt-detach-seed-only=true", "--max-tries=5",
               "--enable-rpc=true", f"--rpc-listen-port={port}", f"--rpc-secret={secret}",
               "--rpc-listen-all=false", f"--stop-with-process={os.getpid()}", f"--gid={gid}"]
        sel = self.extra.get("select")
        if sel:
            cmd.append("--select-file=" + ",".join(str(i) for i in sel))
        if private:
            cmd += ["--enable-dht=false", "--enable-dht6=false", "--enable-peer-exchange=false",
                    "--bt-enable-lpd=false"]
        else:
            # bez startovních uzlů a uloženého DHT aria2 v DHT nikoho nenajde → magnet visí na „Hledám peery“
            st = os.path.join(torrent_state_dir(), "aria2")
            os.makedirs(st, exist_ok=True)
            cmd += ["--enable-dht=true", "--enable-dht6=true", "--bt-enable-lpd=true",
                    "--enable-peer-exchange=true", f"--dht-file-path={os.path.join(st, 'dht.dat')}",
                    f"--dht-file-path6={os.path.join(st, 'dht6.dat')}",
                    "--dht-entry-point=dht.transmissionbt.com:6881",
                    "--dht-entry-point6=dht.transmissionbt.com:6881",
                    "--bt-tracker=" + ",".join(LT.PUBLIC_TRACKERS),
                    "--bt-tracker-connect-timeout=10", "--bt-tracker-timeout=30"]
        self.seed_enabled = bool(seed)
        if seed:
            ratio = float(self.opts.get("seed_ratio", 1.0) or 1.0)
            minutes = int(self.opts.get("seed_minutes", 120) or 120)
            cmd += [f"--seed-ratio={ratio:.2f}", f"--seed-time={minutes}"]
            self.log.emit(f"Po stažení seeduji do poměru {ratio:.1f} nebo nejdéle {minutes} min\n")
        else:
            cmd += ["--seed-time=0"]
        cmd.append(f"--max-download-limit={limit_bytes('dl')}")
        cmd.append(f"--max-upload-limit={limit_bytes('ul')}")
        if SEQ.get("pieces"):
            cmd.append(f"--bt-prioritize-piece=head={SEQ_STEP >> 20}M,tail=8M")
        cmd.append(path or src)
        self.is_torrent = True
        self.private = private
        self.tinfo = info or {}
        plan = Plan("torrent", cmd=cmd, parser="aria2", extractable=True)
        plan.rpc = (port, secret, gid)
        return plan

    def plan_rclone(self, path):
        rc = self.tools.get("rclone")
        if not rc:
            raise DownloadError("rclone není nainstalovaný (Fedora: sudo dnf install rclone)")
        out = self.opts["outdir"]
        is_dir = self.extra.get("dir", False)
        name = path.rstrip("/").split("/")[-1].split(":")[-1] or path.split(":")[0]
        dest = os.path.join(out, safe_name(name)) if is_dir else out
        os.makedirs(dest, exist_ok=True)
        self.titled.emit(self.iid, name, "Úložiště")
        cmd = [rc, "copy", path, dest, "--stats", "1s", "--stats-one-line", "-v",
               "--stats-log-level", "NOTICE"]
        lim = limit_bytes("dl")
        if lim:
            cmd += ["--bwlimit", str(max(1, lim // 1024))]          # rclone: KiB/s
        self.log.emit(f"\n━━━ {path}\n$ {' '.join(cmd)}\n")
        if not is_dir:
            self.saved_path = os.path.join(out, name)
        return Plan("process", cmd=cmd, parser="rclone", extractable=not is_dir)

    # --- torrent přes aria2 RPC
    def rpc(self, method, *params):
        port, secret, _gid = self._rpc
        body = json.dumps({"jsonrpc": "2.0", "id": "s", "method": method,
                           "params": ["token:" + secret, *params]}).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{port}/jsonrpc", data=body,
                                     headers={"Content-Type": "application/json"})
        with self._rpc_opener.open(req, timeout=4) as r:
            d = json.loads(r.read())
        if "error" in d:
            raise DownloadError(d["error"].get("message", "RPC chyba"))
        return d["result"]

    def run_torrent(self, plan):
        self._rpc = plan.rpc
        self._rpc_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        gid = plan.rpc[2]
        kw = {}
        if os.name == "nt":
            kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            self.proc = subprocess.Popen(plan.cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                         stdin=subprocess.DEVNULL, **kw)
        except FileNotFoundError:
            raise DownloadError("aria2c nenalezen")

        def reader():
            for raw in iter(self.proc.stdout.readline, b""):
                line = raw.decode("utf-8", "replace").strip()
                if line and not re.match(r"^\d\d/\d\d \d\d:\d\d:\d\d \[NOTICE\] (Downloading|Seeding|CUID)", line):
                    self.log.emit(line + "\n")
        threading.Thread(target=reader, daemon=True).start()

        keys = ["gid", "status", "totalLength", "completedLength", "uploadLength", "downloadSpeed",
                "uploadSpeed", "connections", "numSeeders", "seeder", "infoHash", "numPieces",
                "pieceLength", "bitfield", "errorCode", "errorMessage", "followedBy", "files",
                "bittorrent", "dir"]
        started = time.time()
        last_scrape = 0
        swarm = {}
        trackers = {t: {"url": t, "status": "", "seeds": None, "peers": None, "msg": ""}
                    for t in self.tinfo.get("trackers", [])}
        peers = []
        last_peers = 0
        st = {}
        ready = False
        try:
            while True:
                if self._stop:
                    try:
                        self.rpc("aria2.forceShutdown")
                    except Exception:
                        pass
                    raise Stopped()
                if self.proc.poll() is not None:
                    if st.get("status") == "complete":
                        break
                    raise DownloadError(st.get("errorMessage") or
                                        f"aria2c skončil (kód {self.proc.returncode})")
                try:
                    st = self.rpc("aria2.tellStatus", gid, keys)
                    ready = True
                except DownloadError as e:
                    if "not found" in str(e).lower() and st.get("followedBy"):
                        gid = st["followedBy"][0]
                        continue
                    time.sleep(0.4)
                    continue
                except Exception:
                    if not ready and time.time() - started < 15:
                        time.sleep(0.3)
                        continue
                    time.sleep(0.5)
                    continue
                if st.get("followedBy"):            # magnet: metadata hotová → skutečný torrent
                    gid = st["followedBy"][0]
                    continue
                lims = (limit_bytes("dl"), limit_bytes("ul"))
                if (gid, lims) != getattr(self, "_applied_limits", None):      # limity platí hned
                    try:
                        self.rpc("aria2.changeOption", gid, {"max-download-limit": str(lims[0]),
                                                             "max-upload-limit": str(lims[1])})
                        self._applied_limits = (gid, lims)
                    except Exception:
                        pass
                status = st.get("status")
                total = int(st.get("totalLength", 0) or 0)
                done = int(st.get("completedLength", 0) or 0)
                up = int(st.get("uploadLength", 0) or 0)
                dls = int(st.get("downloadSpeed", 0) or 0)
                uls = int(st.get("uploadSpeed", 0) or 0)
                seeder = st.get("seeder") == "true"
                bt = st.get("bittorrent") or {}
                name = (bt.get("info") or {}).get("name")
                if name and name != getattr(self, "_tname", None):
                    self._tname = name
                    self.titled.emit(self.iid, name, "")
                for tier in bt.get("announceList") or []:
                    for t in tier:
                        trackers.setdefault(t, {"url": t, "status": "", "seeds": None, "peers": None, "msg": ""})
                ih = st.get("infoHash")
                now = time.time()
                if ih and trackers and now - last_scrape > (60 if swarm else 8):
                    last_scrape = now
                    tot_s = tot_p = 0
                    okc = 0
                    for t in list(trackers.values())[:8]:
                        try:
                            r = T.scrape(t["url"], ih)
                            t.update(status="Funguje", seeds=r["seeds"], peers=r["peers"], msg="")
                            tot_s = max(tot_s, r["seeds"])
                            tot_p = max(tot_p, r["peers"])
                            okc += 1
                        except Exception as e:
                            t.update(status="Chyba" if "scrape" not in str(e) else "Bez scrape", msg=str(e)[:120])
                    if okc:
                        swarm = {"seeds": tot_s, "peers": tot_p}
                if now - last_peers > 2 and status == "active":
                    last_peers = now
                    try:
                        npieces = int(st.get("numPieces", 0) or 0)
                        peers = [{"ip": p.get("ip"), "port": p.get("port"),
                                  "client": T.client_name(p.get("peerId")),
                                  "progress": (T.bitfield_count(p.get("bitfield"), npieces) / npieces * 100)
                                  if npieces else 0,
                                  "dl": int(p.get("downloadSpeed", 0)), "ul": int(p.get("uploadSpeed", 0)),
                                  "seeder": p.get("seeder") == "true"}
                                 for p in self.rpc("aria2.getPeers", gid)]
                    except Exception:
                        pass
                files = [{"index": int(f["index"]), "path": f.get("path", ""), "length": int(f.get("length", 0)),
                          "done": int(f.get("completedLength", 0)), "selected": f.get("selected") == "true"}
                         for f in st.get("files", [])]
                nconn = int(st.get("connections", 0) or 0)
                nseed = int(st.get("numSeeders", 0) or 0)
                det = {
                    "torrent": True, "private": getattr(self, "private", False), "infohash": ih or "",
                    "name": name or self.tinfo.get("name", ""), "total": total, "done": done, "uploaded": up,
                    "dl": dls, "ul": uls, "ratio": (up / done) if done else 0.0,
                    "seeds": nseed, "peers": max(0, nconn - nseed), "swarm_seeds": swarm.get("seeds"),
                    "swarm_peers": swarm.get("peers"), "pieces": int(st.get("numPieces", 0) or 0),
                    "piece_len": int(st.get("pieceLength", 0) or 0), "bitfield": st.get("bitfield", ""),
                    "files": files, "peer_list": peers, "trackers": list(trackers.values()),
                    "dir": st.get("dir", ""), "elapsed": int(now - started), "seeding": seeder,
                    "comment": (bt.get("comment") or ""), "created": bt.get("creationDate"),
                    "mode": bt.get("mode", ""),
                }
                if SEQ.get("pieces") and status == "active" and total and not seeder and \
                        now - getattr(self, "_head_t", 0) > 20:
                    head = seq_head(st.get("bitfield", ""), int(st.get("numPieces", 0) or 0),
                                    int(st.get("pieceLength", 0) or 0), files)
                    if head and head != getattr(self, "_applied_head", SEQ_STEP):
                        try:
                            self.rpc("aria2.changeOption", gid, {"bt-prioritize-piece": f"head={head >> 20}M,tail=8M"})
                            self._applied_head, self._head_t = head, now
                        except Exception:
                            pass
                self.details.emit(self.iid, det)
                pct = done * 100 / total if total else 0
                eta = ""
                if dls > 0 and total:
                    s = int((total - done) / dls)
                    eta = f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"
                if seeder and getattr(self, "seed_enabled", False):
                    if not getattr(self, "seeding", False):
                        self.seeding = True
                        self.status.emit(self.iid, "Seeduje")
                    if files:
                        self.saved_path = os.path.join(st.get("dir", self.opts["outdir"]), name or "") \
                            if bt.get("mode") == "multi" else files[0]["path"]
                    self.emit_progress(100, human(uls) + "/s" if uls else "", f"poměr {det['ratio']:.2f}",
                                       human(total), force=True)
                elif seeder:
                    self.emit_progress(100, "", "", human(total), force=True)
                elif total == 0 or (dls == 0 and done == 0 and nconn == 0):
                    if not getattr(self, "_peerwait", False):
                        self._peerwait = True
                        self.status.emit(self.iid, "Hledám peery…")
                    self.emit_progress(pct, "", "", human(total) if total else "", force=True)
                else:
                    if getattr(self, "_peerwait", False):
                        self._peerwait = False
                        self.status.emit(self.iid, "Stahuje")
                    self.emit_progress(pct, human(dls) + "/s" if dls else "", eta, human(total), force=True)
                if status == "complete":
                    if files:
                        self.saved_path = os.path.join(st.get("dir", self.opts["outdir"]), name or "") \
                            if bt.get("mode") == "multi" else files[0]["path"]
                    try:
                        self.rpc("aria2.shutdown")
                    except Exception:
                        pass
                    break
                if status == "error":
                    code = int(st.get("errorCode") or 0)
                    msg = st.get("errorMessage") or f"chyba aria2 (kód {code})"
                    if "exists, but a control file" in msg:
                        m = re.search(r"File (.+?) exists", msg)
                        msg = (f"Soubor {os.path.basename(m.group(1)) if m else ''} už v cílové složce existuje "
                               "(nejde navázat) – smažte ho, nebo zvolte jinou složku")
                    elif code in ARIA2_ERRORS and not re.search(r"[áčďéěíňóřšťúůýž]", msg):
                        msg = f"{ARIA2_ERRORS[code]} ({msg[:120]})"
                    try:
                        self.rpc("aria2.forceShutdown")
                    except Exception:
                        pass
                    raise DownloadError(msg)
                time.sleep(1.0)
        finally:
            try:
                self.proc.wait(8)
            except Exception:
                self.proc.kill()

    # --- spouštění externích programů
    def run_process(self, cmd, parser):
        kw = {}
        if os.name == "nt":
            kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
        try:
            self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                         stdin=subprocess.DEVNULL, env=env, **kw)
        except FileNotFoundError:
            raise DownloadError(f"Program nenalezen: {cmd[0]}")
        handle = getattr(self, "parse_" + parser)
        self._unsupported = False
        self._last_error = ""
        buf = b""
        try:
            while True:
                chunk = self.proc.stdout.read1(65536)
                if not chunk:
                    break
                buf += chunk
                parts = re.split(rb"[\r\n]", buf)
                buf = parts.pop()
                for p in parts:
                    line = p.decode("utf-8", "replace").strip()
                    if line:
                        handle(line)
            if buf.strip():
                handle(buf.decode("utf-8", "replace").strip())
            rc = self.proc.wait()
        finally:
            cf = getattr(self, "cookie_tmp", None)
            if cf and os.path.exists(cf):
                os.remove(cf)
        self.check()
        if rc != 0:
            if parser == "ytdlp" and self._unsupported:
                raise DownloadError("Na stránce nebylo nalezeno video ani soubor. "
                                    "Zkuste „Odkazy ze stránky…“ (Ctrl+G).")
            if parser == "aria2" and rc in ARIA2_ERRORS:
                raise DownloadError(ARIA2_ERRORS[rc])
            if self._last_error:
                raise DownloadError(self._last_error[:300])
            raise DownloadError(f"{os.path.basename(cmd[0])} skončil s chybou (kód {rc})")

    def emit_progress(self, pct, speed="", eta="", size="", force=False):
        now = time.monotonic()
        if force or now - self._last_emit > 0.4:
            self._last_emit = now
            self.progress.emit(self.iid, float(pct), speed, eta, size)

    def parse_ytdlp(self, line):
        if line.startswith("PROG|"):
            p = (line.split("|", 5) + [""] * 5)[1:6]
            pct, speed, eta, title, total = (x.strip() for x in p)
            try:
                v = float(pct.replace("%", ""))
            except ValueError:
                v = 0.0
            if title and title != "NA" and not getattr(self, "_ct_title", None):
                self.titled.emit(self.iid, title, "")
            self.emit_progress(v, "" if speed in ("NA", "Unknown B/s") else speed,
                               "" if eta in ("NA", "Unknown") else eta,
                               "" if total in ("NA", "N/A") else total)
            return
        if line.startswith(("[Merger]", "[EmbedSubtitle]", "[EmbedThumbnail]", "[Metadata]",
                            "[ExtractAudio]", "[FFmpeg", "[VideoConvertor]")):
            self.status.emit(self.iid, "Zpracovává")
        if "Unsupported URL" in line:
            self._unsupported = True
        if line.startswith("ERROR:"):
            self._last_error = line[6:].strip()
        self.log.emit(line + "\n")

    _ARIA = re.compile(r"\[#\w+\s+(?:SEED\([^)]*\)\s+)?([\d.]+\w*)/([\d.]+\w*)\((\d+)%\)"
                       r"(?:.*?DL:([\d.]+\w*))?(?:.*?ETA:(\w+))?")

    def parse_aria2(self, line):
        tm = re.search(r"\[#\w+\s+([^\]]*)\]", line)
        if tm and ("CN:" in tm.group(1) or "SEED" in tm.group(1)):
            body = tm.group(1)
            cn = re.search(r"CN:(\d+)", body)
            sd = re.search(r"SD:(\d+)", body)
            peers = f"spojení {cn.group(1) if cn else 0}" + (f" · seedů {sd.group(1)}" if sd else "")
            seed = re.match(r"SEED\(([\d.]+)\)", body)
            if seed:
                ul = re.search(r"UL:([\d.]+\w*)", body)
                if not getattr(self, "seeding", False):
                    self.seeding = True
                    self.status.emit(self.iid, "Seeduje")
                self.emit_progress(100, (ul.group(1) + "/s") if ul else "",
                                   f"poměr {float(seed.group(1)):.2f} · {peers}", "")
                return
            m = self._ARIA.search(line)
            if m and m.group(2) not in ("0B", "0"):
                if getattr(self, "_peerwait", False):
                    self._peerwait = False
                    self.status.emit(self.iid, "Stahuje")
                spd = (m.group(4) + "/s") if m.group(4) else ""
                eta = m.group(5) or ""
                self.emit_progress(int(m.group(3)), spd, (eta + " · " if eta else "") + peers, m.group(2))
            else:
                if not getattr(self, "_peerwait", False):
                    self._peerwait = True
                    self.status.emit(self.iid, "Hledám peery…")
                self.emit_progress(0, "", peers, "")
            return
        m = self._ARIA.search(line)
        if m:
            size = m.group(2)
            spd = (m.group(4) + "/s") if m.group(4) else ""
            self.emit_progress(int(m.group(3)), spd, m.group(5) or "", size)
            return
        if line.startswith("FILE:"):
            f = line[5:].strip()
            if f and not f.startswith("[MEMORY]") and not getattr(self, "is_torrent", False):
                self.saved_path = f
                self.titled.emit(self.iid, os.path.basename(f), "")
            return
        m = re.search(r"Download complete:\s*(.+)$", line)
        if m and not m.group(1).startswith("[MEMORY]"):
            self.saved_path = m.group(1).strip()
            self.emit_progress(100, "", "", "", force=True)
        if line.startswith(("***", "===", "---")) or not line.strip():
            return
        if re.match(r"^\d\d/\d\d \d\d:\d\d:\d\d \[NOTICE\] (Downloading|Seeding|CUID)", line):
            return
        self.log.emit(line + "\n")

    _RCLONE = re.compile(r"([\d.]+\s*\w*B)\s*/\s*([\d.]+\s*\w*B),\s*(\d+)%,\s*([\d.]+\s*\w*B/s)"
                         r"(?:,\s*ETA\s*(\S+))?")

    def parse_rclone(self, line):
        m = self._RCLONE.search(line)
        if m:
            self.emit_progress(int(m.group(3)), m.group(4), (m.group(5) or "").replace("-", ""),
                               m.group(2))
            return
        if "ERROR" in line or "Failed to" in line:
            self._last_error = line.split(":", 2)[-1].strip() if ":" in line else line
        self.log.emit(line + "\n")

    _MEGA = re.compile(r"([\d.]+)%\s*-\s*.*?of\s+([\d.]+\s*\w+).*?\(([\d.]+\s*\w+/s)\)")

    def parse_mega(self, line):
        m = self._MEGA.search(line)
        if m:
            self.emit_progress(float(m.group(1)), m.group(3), "", m.group(2))
            return
        m = re.search(r"Downloaded\s+(.+)$", line)
        if m:
            self.saved_path = os.path.join(self.opts["outdir"], m.group(1).strip())
        self.log.emit(line + "\n")

    def parse_7z(self, line):
        m = re.search(r"(\d+)%", line)
        if m:
            self.emit_progress(int(m.group(1)), "", "", "")
            return
        if line.startswith(("ERROR", "Can not", "Wrong password")):
            self.log.emit(line + "\n")

    # --- vestavěný HTTP stahovač
    def download_http(self, plan):
        out = self.opts["outdir"]
        os.makedirs(out, exist_ok=True)
        op = plan.opener or make_opener()
        headers = dict(plan.headers)
        if not getattr(self, "_logged", False):
            self.log.emit(f"\n━━━ {self.url}\n")
        self.log.emit(f"Stahuji: {plan.url}\n")
        req = urllib.request.Request(plan.url, headers=headers)
        r = op.open(req, timeout=60)
        name = plan.filename or filename_from(r.headers, r.geturl())
        path = os.path.join(out, name)
        part = path + ".part"
        total = r.headers.get("Content-Length")
        total = int(total) if total and total.isdigit() else None
        self.titled.emit(self.iid, name, "")
        if os.path.exists(path) and not os.path.exists(part) and total and os.path.getsize(path) == total:
            r.close()
            self.log.emit(f"Soubor už existuje: {path}\n")
            self.saved_path = path
            self.emit_progress(100, "", "", human(total), force=True)
            return
        start = 0
        if os.path.exists(part) and os.path.getsize(part) > 0:
            have = os.path.getsize(part)
            r.close()
            req = urllib.request.Request(plan.url, headers=dict(headers, Range=f"bytes={have}-"))
            r = op.open(req, timeout=60)
            if r.status == 206:
                start = have
                cr = r.headers.get("Content-Range", "")
                if "/" in cr and cr.split("/")[-1].isdigit():
                    total = int(cr.split("/")[-1])
                self.log.emit(f"Navazuji od {human(have)}\n")
        done = start
        t0, d0 = time.monotonic(), done
        speed = 0.0
        lt0, lb = time.monotonic(), 0
        with r, open(part, "ab" if start else "wb") as f:
            while True:
                self.check()
                chunk = r.read(CHUNK)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                now = time.monotonic()
                if now - t0 >= 0.5:
                    speed = (done - d0) / (now - t0)
                    t0, d0 = now, done
                limit = limit_bytes("dl")                 # čte se průběžně → změna platí hned
                if limit:
                    lb += len(chunk)
                    el = time.monotonic() - lt0
                    want = lb / limit - el
                    if want > 0:
                        time.sleep(min(want, 1.0))
                    if el > 2:
                        lt0, lb = time.monotonic(), 0
                pct = done * 100 / total if total else 0
                eta = ""
                if total and speed > 0:
                    s = int((total - done) / speed)
                    eta = f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"
                self.emit_progress(pct, human(speed) + "/s" if speed else "", eta,
                                   human(total) if total else human(done))
        if total and done < total:
            raise DownloadError(f"Stahování nedokončeno ({human(done)} z {human(total)}) – zkuste znovu")
        if os.path.exists(path):
            base, ext = os.path.splitext(path)
            i = 1
            while os.path.exists(f"{base} ({i}){ext}"):
                i += 1
            path = f"{base} ({i}){ext}"
        os.replace(part, path)
        self.saved_path = path
        self.emit_progress(100, "", "", human(done), force=True)
        self.log.emit(f"✔ Uloženo: {path}\n")

    # --- rozbalení
    def extract(self, path):
        if not os.path.isfile(path) or not ARCHIVE.search(path):
            return
        m = re.search(r"\.part(\d+)\.rar$", path, re.I)
        if m and int(m.group(1)) != 1:
            return
        stem = re.sub(r"(\.part\d+)?\.(rar|zip|7z)$|\.(tar(\.\w+)?|tgz|tbz2|txz)$", "",
                      os.path.basename(path), flags=re.I)
        dest = os.path.join(os.path.dirname(path), safe_name(stem))
        os.makedirs(dest, exist_ok=True)
        self.status.emit(self.iid, "Rozbaluje")
        self.emit_progress(0, "", "", "", force=True)
        self.log.emit(f"Rozbaluji do: {dest}\n")
        sz = self.tools.get("7z")
        if sz:
            cmd = [sz, "x", "-y", "-bsp1", "-bso0", "-p", f"-o{dest}", path]
            try:
                self.run_process(cmd, "7z")
            except DownloadError as e:
                raise DownloadError(f"Rozbalení selhalo: {e} (archiv s heslem?)")
        elif path.lower().endswith(".zip"):
            with zipfile.ZipFile(path) as z:
                z.extractall(dest)
        elif re.search(r"\.(tar(\.\w+)?|tgz|tbz2|txz)$", path, re.I):
            with tarfile.open(path) as t:
                try:
                    t.extractall(dest, filter="data")
                except TypeError:
                    t.extractall(dest)
        else:
            self.log.emit("Pro rozbalení RAR/7z nainstalujte 7-Zip (p7zip)\n")
            return
        if self.opts.get("extract_delete"):
            folder = os.path.dirname(path)
            base = re.sub(r"(\.part\d+)?\.rar$", "", os.path.basename(path), flags=re.I)
            for f in os.listdir(folder):
                if f == os.path.basename(path) or re.fullmatch(re.escape(base) + r"\.(part\d+\.rar|r\d\d|rar)", f, re.I):
                    try:
                        os.remove(os.path.join(folder, f))
                    except OSError:
                        pass
        self.log.emit("✔ Rozbaleno\n")
