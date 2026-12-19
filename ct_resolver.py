# -*- coding: utf-8 -*-
"""Náhradní resolver pro iVysílání ČT (yt-dlp extraktor hlásí "Failed to find IDEC id").
Vezme ID videa, zeptá se stream API ČT a vrátí odkaz na MPD, který se předá yt-dlp.
Funguje jen pro videa bez DRM. Odkaz na MPD vyprší cca za hodinu."""
import html, json, re, urllib.parse, urllib.request

UA = "Mozilla/5.0 (X11; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0"
API = ("https://api.ceskatelevize.cz/video/v1/playlist-vod/v1/stream-data/media/external/"
       "{id}?canPlayDrm=false&quality=web&streamType=dash&origin=ivysilani")


class CTError(Exception):
    pass


def is_ct(url):
    h = urllib.parse.urlparse(url).netloc.lower().split(":")[0]
    return h == "ceskatelevize.cz" or h.endswith(".ceskatelevize.cz")


def _get(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "cs,en;q=0.7",
                                               "Referer": "https://www.ceskatelevize.cz/"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def _walk(o):
    if isinstance(o, dict):
        for k, v in o.items():
            yield k, v
            yield from _walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from _walk(v)


def _ids_from_url(url):
    path = urllib.parse.urlparse(url).path
    return [s for s in path.split("/") if re.fullmatch(r"\d{9,}", s)][::-1]


def _ids_from_page(page, url):
    out = []
    pats = [r'"idec"\s*:\s*"?(\d{6,})', r'"externalId"\s*:\s*"?(\d{6,})', r'"videoId"\s*:\s*"?(\d{6,})',
            r'"mediaId"\s*:\s*"?(\d{6,})', r'/porady/[^"\'/\s]+/(\d{9,})']
    for p in pats:
        for m in re.finditer(p, page):
            if m.group(1) not in out:
                out.append(m.group(1))
    return out


def _title(page):
    m = re.search(r"<title>(.*?)</title>", page, re.S | re.I)
    if not m:
        return None
    t = html.unescape(m.group(1)).strip()
    t = re.sub(r"\s*[-–|]\s*iVysílání.*$", "", t).strip()
    return t or None


def _api_title(data):
    """Název z odpovědi API: „Seriál – Epizoda“, jinak název pořadu/filmu."""
    show = (data.get("showTitle") or "").strip()
    ep = (data.get("episodeTitle") or "").strip()
    title = (data.get("title") or "").strip()
    if show and ep and ep != show:
        return f"{show} - {ep}"
    return ep or title or show or None


def _mpd_for(vid):
    """Vrací (mpd_url, chyba, název) – bez sdíleného stavu, takže může běžet víc ČT stahování naráz."""
    return _mpd_inner(vid)


def _mpd_inner(vid):
    try:
        data = json.loads(_get(API.format(id=vid)))
    except Exception:
        return None, "API nevrátilo platnou odpověď", None
    raw = json.dumps(data, ensure_ascii=False)
    title = _api_title(data) if isinstance(data, dict) else None
    if "UNSUPPORTED_DRM" in raw:
        return None, "DRM", title
    cands = []
    for st in data.get("streams") or []:
        if isinstance(st, dict) and isinstance(st.get("url"), str):
            cands.append(st["url"])
    for k, v in _walk(data):
        if isinstance(v, str) and v.startswith("http") and ".mpd" in v and v not in cands:
            cands.append(v)
    if not cands:
        return None, "v odpovědi není odkaz na stream; odpověď API: " + raw[:600], title
    url = cands[0]
    if ".mpd" in url:
        return url, None, title
    # stream.url je "cdn/uri/get" – vrací buď přímo MPD, nebo odkaz na něj
    try:
        body = _get(url).strip()
    except Exception as e:
        return None, f"nelze načíst stream url: {e}", title
    if body.startswith("<") and "<MPD" in body[:2000]:
        return url, None, title
    if body.startswith("http"):
        return body.splitlines()[0].strip(), None, title
    try:
        for k, v in _walk(json.loads(body)):
            if isinstance(v, str) and v.startswith("http"):
                return v, None, title
    except Exception:
        pass
    return None, "stream url nevrátilo MPD ani odkaz: " + body[:300], title


def resolve(url, log=lambda s: None):
    """Vrátí (mpd_url, název). Při neúspěchu vyhodí CTError."""
    page, title = "", None
    ids = _ids_from_url(url)
    if not ids:
        try:
            page = _get(url)
            title = _title(page)
        except Exception as e:
            raise CTError(f"Nelze načíst stránku ČT: {e}")
        ids = _ids_from_page(page, url)
    if not ids:
        raise CTError("Na stránce jsem nenašel ID videa (ČT změnila web). "
                      "Zkuste odkaz přímo na epizodu (končí dlouhým číslem).")
    drm = False
    for vid in ids[:8]:
        log(f"ČT: zkouším ID {vid}\n")
        mpd, err, api_title = _mpd_for(vid)
        if mpd:
            return mpd, (api_title or title or "ČT video")
        drm = drm or err == "DRM"
        log(f"ČT: ID {vid}: {err}\n")
    raise CTError("Video je chráněné DRM, nejde stáhnout." if drm
                  else "Stream API ČT nevrátilo použitelný odkaz.")


if __name__ == "__main__":
    import sys
    print(resolve(sys.argv[1], print))
