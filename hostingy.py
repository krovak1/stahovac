# -*- coding: utf-8 -*-
"""
Další souborové hostingy: Fastshare, Datoid, Hellspy, Sdílej, Prehraj.to, Rapidgator, 1fichier.

Přihlášení se bere z Účtů (klíč = název hostingu malými písmeny):
  * Jméno a heslo – API (Datoid, Rapidgator), přihlašovací formulář (ostatní),
                    1fichier: do hesla API klíč (Premium)
  * Cookies z prohlížeče – nejspolehlivější: stačí být na webu přihlášený ve Firefoxu/Chrome
Bez přihlášení stahuje, co hosting zdarma dovolí (často pomalu; captcha opsat neumíme).
"""

import html
import json
import re
import threading
import urllib.parse
import urllib.request

import stahovani as S
from stahovani import DownloadError, Plan, http_get, make_opener, safe_name

_sessions = {}          # klíč účtu → přihlášený opener
_lock = threading.Lock()


# ------------------------------------------------------------------ pomocné

class DirectFile(Exception):
    """Adresa místo stránky rovnou vrací soubor (typicky přihlášený / premium účet)."""
    def __init__(self, url, headers, opener):
        super().__init__(url)
        self.url, self.headers, self.opener = url, headers, opener


def _page(op, url, data=None, headers=None):
    """Načte HTML stránku. Když adresa vrátí soubor, nestahuje ho, ale vyhodí DirectFile."""
    if isinstance(data, dict):
        data = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(url, data=data, headers=headers or {})
    with op.open(req, timeout=30) as r:
        h = r.headers
        ctype = (h.get("Content-Type") or "").split(";")[0].strip().lower()
        attach = "attachment" in (h.get("Content-Disposition") or "").lower()
        if attach or (ctype and not ctype.startswith(("text/", "application/xhtml", "application/json",
                                                      "application/javascript"))):
            if data is None:
                raise DirectFile(r.geturl(), h, op)
        body = r.read(4 * 1024 * 1024)          # stránka nikdy nemá víc než pár MB
        return r.geturl(), h, body.decode("utf-8", "replace")


def _direct_plan(e, title=""):
    name = S.filename_from(e.headers, e.url)
    return Plan("http", url=e.url, opener=e.opener, filename=safe_name(name) if name else None,
                title=title or name)


def direct_ok(fn):
    """Resolver: když hosting místo stránky rovnou pošle soubor, stáhne se přímo."""
    def wrap(task, url):
        try:
            return fn(task, url)
        except DirectFile as e:
            task.log.emit(f"přímé stažení: {e.url}\n")
            return _direct_plan(e)
    wrap.__name__ = fn.__name__
    return wrap


def _acc(task, key):
    try:
        return task.account(key) or {}
    except Exception:
        return {}


def _title(page):
    for pat in (r'<meta[^>]+property="og:title"[^>]+content="([^"]+)"', r"<h1[^>]*>\s*([^<]{3,200}?)\s*</h1>",
                r"<title>\s*([^<]+?)\s*</title>"):
        m = re.search(pat, page, re.I)
        if m:
            t = html.unescape(m.group(1)).strip()
            t = re.split(r"\s+[|–-]\s+(?:Fastshare|Datoid|Hellspy|Sdilej|Prehraj|Rapidgator|1fichier)", t, flags=re.I)[0]
            return t.strip()
    return ""


def _size(page):
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*(B|kB|KB|MB|GB|TB|KiB|MiB|GiB|TiB)\b", page)
    if not m:
        return 0
    n = float(m.group(1).replace(",", "."))
    mult = {"b": 1, "kb": 1 << 10, "kib": 1 << 10, "mb": 1 << 20, "mib": 1 << 20,
            "gb": 1 << 30, "gib": 1 << 30, "tb": 1 << 40, "tib": 1 << 40}[m.group(2).lower()]
    return int(n * mult)


def _gone(page):
    return re.search(r"soubor (?:byl |nebyl )?(?:smazán|odstraněn|nenalezen|nalezen)|súbor (?:bol |nebol )?(?:zmazaný|odstránený|nájdený)|"
                     r"file (?:was |has been )?(?:deleted|removed|not found)|404 not found|neexistuje", page, re.I)


def _form_login(op, start_urls, user, pw):
    """Obecné přihlášení: najde formulář s polem pro heslo, vyplní ho a odešle."""
    for start in start_urls:
        try:
            final, _h, page = _page(op, start)
        except Exception:
            continue
        for fm in re.finditer(r"<form\b([^>]*)>(.*?)</form>", page, re.I | re.S):
            attrs, body = fm.group(1), fm.group(2)
            if not re.search(r'type=["\']?password', body, re.I):
                continue
            action = re.search(r'action=["\']([^"\']*)', attrs, re.I)
            target = urllib.parse.urljoin(final, html.unescape(action.group(1)) if action else final)
            data = {}
            for inp in re.finditer(r"<input\b[^>]*>", body, re.I):
                tag = inp.group(0)
                nm = re.search(r'name=["\']([^"\']+)', tag, re.I)
                if not nm:
                    continue
                name = html.unescape(nm.group(1))
                tp = (re.search(r'type=["\']?(\w+)', tag, re.I) or [None, "text"])[1].lower()
                val = re.search(r'value=["\']([^"\']*)', tag, re.I)
                val = html.unescape(val.group(1)) if val else ""
                if tp == "password":
                    data[name] = pw
                elif tp in ("text", "email") and re.search(r"mail|login|user|name|jmeno|nick", name, re.I):
                    data[name] = user
                elif tp == "checkbox":
                    if re.search(r"remember|perm|trvale|zapamat", name, re.I):
                        data[name] = val or "on"
                elif tp in ("hidden", "submit"):
                    data.setdefault(name, val)
            if pw not in data.values():
                continue
            try:
                _f, _h, after = _page(op, target, data=data, headers={"Referer": final})
            except urllib.error.HTTPError as e:
                if e.code in (401, 403):
                    raise DownloadError("Přihlášení odmítnuto – zkontrolujte jméno a heslo")
                raise
            if re.search(r'type=["\']?password', after, re.I) and re.search(
                    r"nesprávn|špatn|chybn|invalid|incorrect|wrong", after, re.I):
                raise DownloadError("Přihlášení se nepovedlo – zkontrolujte jméno a heslo")
            return True
    return False


def session(task, key, login_urls, special=None):
    """Opener s přihlášením podle účtu (cookies z prohlížeče / souboru, nebo jméno a heslo)."""
    acc = _acc(task, key)
    mode = acc.get("mode", "none")
    if mode in ("browser", "file"):
        op = make_opener(acc, acc.get("cookiefile") if mode == "file" else None)
        if not len(op.jar):
            task.log.emit("⚠ Cookies se nepodařilo načíst – stahuji bez přihlášení\n")
        return op, True
    if mode == "password" and acc.get("user"):
        sk = (key, acc["user"])
        with _lock:
            if sk in _sessions:
                return _sessions[sk], True
            op = make_opener()
            ok = special(op, acc["user"], acc.get("password", "")) if special else False
            if not ok:
                ok = _form_login(op, login_urls, acc["user"], acc.get("password", ""))
            if not ok:
                task.log.emit("⚠ Přihlašovací formulář nenalezen – použijte v Účtech „Cookies z prohlížeče“\n")
                return op, False
            task.log.emit(f"{key}: přihlášeno\n")
            _sessions[sk] = op
            return op, True
    return make_opener(), False


def _find_link(page, base, patterns):
    for pat in patterns:
        m = re.search(pat, page, re.I)
        if m:
            return urllib.parse.urljoin(base, html.unescape(m.group(1)))
    return None


def _is_file(op, url):
    try:
        info = S.probe(op, url)
        return None if info["html"] else info
    except Exception:
        return None


def _scrape(task, url, name, key, login_urls, patterns, free_hint, special=None, conns_free=1):
    op, logged = session(task, key, login_urls, special)
    final, _h, page = _page(op, url)
    if _gone(page) and not _find_link(page, final, patterns):
        raise DownloadError(f"{name}: soubor neexistuje nebo byl smazán")
    title = _title(page)
    link = _find_link(page, final, patterns)
    if link:
        info = _is_file(op, link)
        if info:
            return Plan("http", url=info["url"], opener=op, filename=safe_name(info["name"]) or None,
                        title=title or info["name"], conns=None if logged else conns_free)
    if not re.search(r"g-recaptcha|hcaptcha|recaptcha/api", page, re.I):
        link = free_download(task, op, final, page, name, patterns, title)
        if link:
            info = _is_file(op, link)
            if info:
                task.log.emit(f"{name}: stahuji zdarma\n")
                return Plan("http", url=info["url"], opener=op, filename=safe_name(info["name"]) or None,
                            title=title or info["name"], conns=conns_free)
    if re.search(r"g-recaptcha|hcaptcha|recaptcha/api", page, re.I):
        raise DownloadError(f"{name}: stažení zdarma chce „Nejsem robot“ (reCAPTCHA), to zatím neumím. {free_hint}")
    if not logged:
        raise DownloadError(f"{name}: bez přihlášení stáhnout nelze. {free_hint}")
    if re.search(r"kredit|credit|dobít|nemáte dostatek|nedostatek", page, re.I):
        raise DownloadError(f"{name}: na účtu není dost kreditu")
    raise DownloadError(f"{name}: odkaz ke stažení nenalezen (změnil se web?). {free_hint}")


HINT = "V Účtech u hostingu zadejte jméno a heslo, nebo „Cookies z prohlížeče“ (stačí být přihlášený v prohlížeči)."


# ------------------------------------------------------------------ Fastshare
# Stejná služba běží na více doménách (fastshare.cz, fastshare.cloud, fastshare.live…);
# účet a přihlášení jsou na fastshare.cz, proto se při přihlášení stahuje přes fastshare.cz.
FS_DOMAINS = ["fastshare.cz", "fastshare.cloud", "fastshare.live", "fastshare.sk", "fastshare.eu"]
FS_LINKS = [r'["\'](https?://data\d*\.fastshare\.\w+/download\.php\?[^"\'\s<>]+)',
            r'["\'](https?://[^"\'\s<>]*fastshare\.\w+/[^"\'\s<>]*download\.php\?[^"\'\s<>]+)',
            r'["\'](https?://[a-z0-9.-]*fastshare\.\w+/[^"\'\s<>]*(?:dwn|stahnout|getfile)[^"\'\s<>]*)',
            r'action=["\'](https?://data\d*\.fastshare\.\w+/[^"\']+)']


def _fs_login(op, user, pw):
    for base in ("https://fastshare.cz", "https://fastshare.cloud"):
        for path, data in (("/sql.php", {"login": user, "heslo": pw}),
                           ("/login", {"login": user, "heslo": pw, "email": user, "password": pw})):
            try:
                _f, _h, page = _page(op, base + path, data=data, headers={"Referer": base + "/"})
            except Exception:
                continue
            if "odhlásit" in page.lower() or "logout" in page.lower() or any(
                    c.name.lower() in ("fastshare", "lg", "user", "fs_user") or "login" in c.name.lower()
                    or "sess" in c.name.lower() for c in op.jar):
                return True
    return False


CAPTCHA_IMG = re.compile(r'<img\b[^>]*\bsrc=["\']([^"\']*(?:captcha|securimage|kod|code|antispam|verif)[^"\']*)', re.I)
CAPTCHA_FIELD = re.compile(r"captcha|code|kod|secur|antispam|answer|overeni|verif", re.I)


def _forms(page):
    for fm in re.finditer(r"<form\b([^>]*)>(.*?)</form>", page, re.I | re.S):
        yield fm.group(1), fm.group(2)


def _inputs(body):
    out = []
    for inp in re.finditer(r"<input\b[^>]*>", body, re.I):
        tag = inp.group(0)
        nm = re.search(r'name=["\']([^"\']+)', tag, re.I)
        if not nm:
            continue
        tp = (re.search(r'type=["\']?(\w+)', tag, re.I) or [None, "text"])[1].lower()
        vl = re.search(r'value=["\']([^"\']*)', tag, re.I)
        out.append((html.unescape(nm.group(1)), tp, html.unescape(vl.group(1)) if vl else ""))
    return out


def free_download(task, op, final, page, name, patterns, title=""):
    """Stažení zdarma přes formulář na stránce. Je-li v něm obrázkový kód (captcha),
    ukáže ho uživateli k opsání (až 3 pokusy). Vrací přímý odkaz na soubor, nebo None."""
    for attempt in range(3):
        target = None
        for attrs, body in _forms(page):
            act = re.search(r'action=["\']([^"\']*)', attrs, re.I)
            act = html.unescape(act.group(1)) if act else ""
            if re.search(r'type=["\']?password', body, re.I) or re.search(r"login|prihlas|search|hledat", act, re.I):
                continue
            img = CAPTCHA_IMG.search(body)
            if not re.search(r"free|zdarma|download|stahn|dwn|slow|pomal", act + body, re.I) and not img:
                continue
            data, cap_field = {}, None
            for nm, tp, vl in _inputs(body):
                if tp in ("checkbox", "radio") and not vl:
                    continue
                if tp in ("text", "number", "tel") and (CAPTCHA_FIELD.search(nm) or (img and not cap_field)):
                    cap_field = nm
                    continue
                data[nm] = vl
            if img:
                if task is None or not hasattr(task, "ask_captcha"):
                    return None
                src = urllib.parse.urljoin(final, html.unescape(img.group(1)))
                try:
                    _u, _h, raw = http_get(op, src, headers={"Referer": final})
                except Exception as e:
                    raise DownloadError(f"{name}: obrázek s kódem se nepodařilo načíst ({e})")
                code = task.ask_captcha(raw, name, title)
                if not code:
                    raise DownloadError(f"{name}: opsání kódu zrušeno")
                data[cap_field or "captcha"] = code.strip()
            target = urllib.parse.urljoin(final, act or final)
            post = re.search(r'method=["\']?post', attrs, re.I)
            break
        if not target:
            return None
        enc = urllib.parse.urlencode(data)
        req = (urllib.request.Request(target, data=enc.encode(), headers={"Referer": final}) if post else
               urllib.request.Request(target + ("&" if "?" in target else "?") + enc, headers={"Referer": final}))
        with op.open(req, timeout=30) as r:
            if "text/html" not in (r.headers.get("Content-Type") or "").lower():
                return r.geturl()
            final, page = r.geturl(), r.read().decode("utf-8", "replace")
        link = _find_link(page, final, patterns)
        if link:
            return link
        if CAPTCHA_IMG.search(page):
            task.log.emit(f"{name}: kód nebyl správně, zkuste znovu\n")
            continue                        # špatně opsaný kód → nový obrázek
        m = re.search(r"(?:počkejte|čekejte|wait)[^0-9]{0,40}(\d+)\s*(s|sek|min)", page, re.I)
        if m:
            raise DownloadError(f"{name}: zdarma lze stahovat znovu až za {m.group(1)} {m.group(2)}")
        return None
    raise DownloadError(f"{name}: kód se 3× nepodařilo opsat správně")


@direct_ok
def resolve_fastshare(task, url):
    name = "Fastshare"
    op, logged = session(task, "fastshare", ["https://fastshare.cz/login", "https://fastshare.cz/"], special=_fs_login)
    u = urllib.parse.urlparse(url)
    tries = [url]
    if logged and u.hostname and not u.hostname.endswith("fastshare.cz"):
        tries.insert(0, urllib.parse.urlunparse(u._replace(netloc="fastshare.cz")))   # účet platí na .cz
    final = page = ""
    for t in tries:
        try:
            final, _h, page = _page(op, t)
            if _find_link(page, final, FS_LINKS) or not _gone(page):
                break
        except DirectFile:
            raise
        except Exception as e:
            task.log.emit(f"{name}: {t} – {e}\n")
    if not page:
        raise DownloadError(f"{name}: stránku souboru se nepodařilo načíst")
    title = _title(page)
    link = _find_link(page, final, FS_LINKS)
    if not link and _gone(page):
        raise DownloadError(f"{name}: soubor neexistuje nebo byl smazán")
    if not link:
        link = free_download(task, op, final, page, name, FS_LINKS, title)
        if link:
            task.log.emit(f"{name}: stahuji zdarma (pomalu)\n")
    if link:
        info = _is_file(op, link)
        if info:
            return Plan("http", url=info["url"], opener=op, filename=safe_name(info["name"]) or None,
                        title=title or info["name"], conns=None if logged else 1)
    # diagnostika do výpisu – pomůže, když Fastshare změní web
    cands = sorted(set(re.findall(r'(?:href|action|src)=["\']([^"\']{4,160})', page)))
    task.log.emit(f"{name}: stránka {final} ({len(page)} znaků), přihlášen: {'ano' if logged else 'ne'}\n"
                  f"  odkazy na stránce: {', '.join(c for c in cands if not c.endswith(('.css', '.png', '.svg', '.ico')))[:1500]}\n")
    if re.search(r"g-recaptcha|hcaptcha|recaptcha/api", page, re.I):
        raise DownloadError(f"{name}: stažení zdarma chce „Nejsem robot“ (reCAPTCHA), to zatím neumím. {HINT}")
    if logged and re.search(r"kredit|credit|dobít|nemáte dostatek", page, re.I):
        raise DownloadError(f"{name}: na účtu není dost kreditu, nebo odkaz ke stažení nenalezen")
    raise DownloadError(f"{name}: odkaz ke stažení nenalezen – pošlete prosím Výpis stahování. "
                        + ("" if logged else HINT))


# ------------------------------------------------------------------ Datoid (API)

@direct_ok
def resolve_datoid(task, url):
    acc = _acc(task, "datoid")
    op = make_opener()
    if acc.get("mode") == "password" and acc.get("user"):
        q = urllib.parse.urlencode({"email": acc["user"], "password": acc.get("password", "")})
        _u, _h, body = http_get(op, "https://api.datoid.cz/v1/login?" + q)
        d = json.loads(body or b"{}")
        if not d.get("success") or not d.get("token"):
            raise DownloadError("Datoid: přihlášení se nepovedlo – zkontrolujte e-mail a heslo")
        q = urllib.parse.urlencode({"token": d["token"], "url": url})
        _u, _h, body = http_get(op, "https://api.datoid.cz/v1/get-download-link?" + q)
        d = json.loads(body or b"{}")
        link = d.get("download_link")
        if not link:
            err = d.get("error") or "nevrátil odkaz"
            if "credit" in str(err).lower():
                err = "na účtu není dost kreditu"
            raise DownloadError(f"Datoid: {err}")
        return Plan("http", url=link, opener=op)
    return _scrape(task, url, "Datoid", "datoid", ["https://datoid.cz/prihlaseni"],
                   [r'href=["\']([^"\']*/f/[^"\']*\?request=[^"\']*)', r'["\'](https?://[^"\'\s]*\.datoid\.cz/[^"\'\s]*download[^"\'\s]*)'],
                   "Stahování z Datoidu vyžaduje účet s kreditem.")


# ------------------------------------------------------------------ Hellspy, Sdílej

@direct_ok
def resolve_hellspy(task, url):
    return _scrape(task, url, "Hellspy", "hellspy", ["https://www.hellspy.to/", "https://www.hellspy.cz/"],
                   [r'["\'](https?://[^"\'\s<>]*/download/[^"\'\s<>]+)', r'href=["\']([^"\']*\?download=[^"\']*)',
                    r'["\'](https?://[^"\'\s<>]*hellspy[^"\'\s<>]*/files/[^"\'\s<>]+)'],
                   HINT)


@direct_ok
def resolve_sdilej(task, url):
    return _scrape(task, url, "Sdílej", "sdilej", ["https://sdilej.cz/prihlaseni/", "https://sdilej.cz/"],
                   [r'href=["\'](https?://[^"\']*sdilej\.cz/(?:free|premium)?/?download[^"\']*)',
                    r'href=["\']([^"\']*/(?:free|fast)-download/[^"\']*)',
                    r'["\'](https?://[^"\'\s<>]*\.sdilej\.cz/[^"\'\s<>]+)'],
                   HINT)


# ------------------------------------------------------------------ Prehraj.to

@direct_ok
def resolve_prehrajto(task, url):
    op, logged = session(task, "prehrajto", ["https://prehraj.to/"])
    final, _h, page = _page(op, url)
    title = _title(page)
    if logged:                         # premium: originální soubor
        info = _is_file(op, final.split("?")[0] + "?do=download")
        if info:
            return Plan("http", url=info["url"], opener=op, filename=safe_name(info["name"]), title=title)
    srcs = re.findall(r'src\s*:\s*["\'](https?://[^"\']+)["\'][^}]*?(?:label|res)\s*:\s*["\']?(\d{3,4})', page)
    if not srcs:
        srcs = [(u, "0") for u in re.findall(r'["\'](https?://[^"\'\s]+\.(?:mp4|m3u8)[^"\'\s]*)', page)]
    if not srcs:
        if _gone(page):
            raise DownloadError("Prehraj.to: video neexistuje nebo bylo smazáno")
        raise DownloadError("Prehraj.to: video nenalezeno. " + HINT)
    best = max(srcs, key=lambda s: int(s[1] or 0))[0]
    best = html.unescape(best)
    name = safe_name((title or "video") + ".mp4")
    if ".m3u8" in best:
        return Plan("http", url=best, title=title, filename=name, hls=True)
    return Plan("http", url=best, opener=op, filename=name, title=title)


# ------------------------------------------------------------------ Rapidgator (API)

_rg_tokens = {}


@direct_ok
def resolve_rapidgator(task, url):
    m = re.search(r"/file/([0-9a-f]{20,})", url)
    if not m:
        raise DownloadError("Rapidgator: v odkazu chybí ID souboru")
    acc = _acc(task, "rapidgator")
    if not (acc.get("mode") == "password" and acc.get("user")):
        raise DownloadError("Rapidgator stahuje zdarma jen s captchou – zadejte v Účtech Premium účet.")
    op = make_opener()
    api = "https://rapidgator.net/api/v2"
    with _lock:
        tok = _rg_tokens.get(acc["user"])
        if not tok:
            q = urllib.parse.urlencode({"login": acc["user"], "password": acc.get("password", "")})
            _u, _h, body = http_get(op, f"{api}/user/login?{q}")
            d = json.loads(body or b"{}")
            tok = ((d.get("response") or {}).get("token"))
            if not tok:
                raise DownloadError(f"Rapidgator: přihlášení se nepovedlo ({d.get('details') or d.get('status')})")
            _rg_tokens[acc["user"]] = tok
    q = urllib.parse.urlencode({"token": tok, "file_id": m.group(1)})
    try:
        _u, _h, body = http_get(op, f"{api}/file/info?{q}")
        fi = ((json.loads(body).get("response") or {}).get("file") or {})
    except Exception:
        fi = {}
    _u, _h, body = http_get(op, f"{api}/file/download?{q}")
    d = json.loads(body or b"{}")
    link = (d.get("response") or {}).get("download_url")
    if not link:
        _rg_tokens.pop(acc["user"], None)
        raise DownloadError(f"Rapidgator: {d.get('details') or 'nevrátil odkaz ke stažení'}")
    name = fi.get("name")
    return Plan("http", url=link, filename=safe_name(name) if name else None, title=name)


# ------------------------------------------------------------------ 1fichier

@direct_ok
def resolve_1fichier(task, url):
    acc = _acc(task, "1fichier")
    key = acc.get("password") if acc.get("mode") == "password" else ""
    op = make_opener()
    if key:
        req = urllib.request.Request("https://api.1fichier.com/v1/download/get_token.cgi",
                                     data=json.dumps({"url": url}).encode(),
                                     headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                                              "User-Agent": S.UA})
        with op.open(req, timeout=30) as r:
            d = json.load(r)
        if d.get("status") != "OK" or not d.get("url"):
            raise DownloadError(f"1fichier: {d.get('message') or 'chyba API'}")
        return Plan("http", url=d["url"])
    final, _h, page = _page(op, url)
    if _gone(page):
        raise DownloadError("1fichier: soubor neexistuje nebo byl smazán")
    title = _title(page)
    m = re.search(r"(?:must wait|devez attendre)[^0-9]*(\d+)\s*min", page, re.I)
    if m:
        raise DownloadError(f"1fichier: zdarma lze stahovat znovu až za {m.group(1)} min")
    data = dict(re.findall(r'<input[^>]+name="([^"]+)"[^>]+value="([^"]*)"', page))
    data.pop("pass", None)
    _f, _h, page2 = _page(op, final, data=data or {"submit": "Download"}, headers={"Referer": final})
    link = _find_link(page2, final, [r'href="(https?://[a-z0-9-]+\.1fichier\.com/[A-Za-z0-9]{6,}[^"]*)"[^>]*class="ok',
                                     r'href="(https?://[a-z0-9-]+\.1fichier\.com/c\d+[^"]*)"'])
    if not link:
        raise DownloadError("1fichier: odkaz zdarma nenalezen – pro Premium vložte v Účtech do hesla API klíč")
    return Plan("http", url=link, opener=op, title=title, conns=1)


# ------------------------------------------------------------------ přehled (pro Sběrač, bez čerpání kreditu)

def page_info(url, acc):
    """Název a velikost ze stránky souboru, bez generování odkazu ke stažení."""
    op = make_opener(acc, acc.get("cookiefile") if acc.get("mode") == "file" else None)
    try:
        _f, _h, page = _page(op, url)
    except DirectFile as e:
        size = e.headers.get("Content-Length")
        return {"name": S.filename_from(e.headers, e.url), "size": int(size) if size and size.isdigit() else 0,
                "status": "Dostupné"}
    if _gone(page):
        return {"status": "Nedostupné", "msg": "soubor smazán"}
    return {"name": _title(page), "size": _size(page), "status": "Dostupné"}


# název, domény, resolver, barva, klíč účtu
EXTRA = [
    ("Fastshare", FS_DOMAINS, resolve_fastshare, "#e94e1b", "fastshare"),
    ("Datoid", ["datoid.cz", "datoid.sk"], resolve_datoid, "#00a0e3", "datoid"),
    ("Hellspy", ["hellspy.cz", "hellspy.sk", "hellspy.to", "hellspy.com"], resolve_hellspy, "#c0392b", "hellspy"),
    ("Sdílej", ["sdilej.cz"], resolve_sdilej, "#27ae60", "sdilej"),
    ("Prehraj.to", ["prehraj.to", "prehrajto.cz"], resolve_prehrajto, "#ff6a00", "prehrajto"),
    ("Rapidgator", ["rapidgator.net", "rg.to", "rapidgator.asia"], resolve_rapidgator, "#2c7be5", "rapidgator"),
    ("1fichier", ["1fichier.com", "alterupload.com", "cjoint.net", "desfichiers.com", "dfichiers.com",
                  "megadl.fr", "mesfichiers.org", "piecejointe.net", "pjointe.com", "tenvoi.com", "dl4free.com"],
     resolve_1fichier, "#f39c12", "1fichier"),
]
