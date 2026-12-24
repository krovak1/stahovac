# -*- coding: utf-8 -*-
"""
Torrenty přes libtorrent (stejná knihovna jako qBittorrent / Deluge).

Proti aria2 umí mnohem lépe magnet odkazy: DHT se sám rozjede přes startovní uzly, peery hledá
i přes PEX, LSD a uTP, čte velikost roje z trackerů a pamatuje si stav (resume) – po restartu
navazuje bez kontroly celého souboru.

Jedna sdílená relace pro celý program; každá úloha (Task) má v ní svůj torrent.
Když libtorrent není nainstalovaný, Stahovač použije aria2 (available() → False).
"""

import os
import threading
import time
import urllib.parse

import torrenty as T

try:
    import libtorrent as lt
except Exception:                       # není nainstalovaný / chybí knihovny
    lt = None

DHT_NODES = ("dht.libtorrent.org:25401,router.bittorrent.com:6881,dht.transmissionbt.com:6881,"
             "router.utorrent.com:6881,dht.aelitis.com:6881")

# veřejné trackery – přidávají se jen k veřejným torrentům a magnetům (nikdy k privátním)
PUBLIC_TRACKERS = [
    "udp://tracker.opentrackr.org:1337/announce",
    "udp://open.stealth.si:80/announce",
    "udp://tracker.torrent.eu.org:451/announce",
    "udp://exodus.desync.com:6969/announce",
    "udp://open.demonii.com:1337/announce",
    "udp://tracker.openbittorrent.com:6969/announce",
    "udp://explodie.org:6969/announce",
    "udp://tracker.dler.org:6969/announce",
    "https://tracker.tamersunion.org:443/announce",
    "http://tracker.openbittorrent.com:80/announce",
]


def available():
    return lt is not None


def retry():
    """Zkusí libtorrent načíst znovu (po doinstalování za běhu programu)."""
    global lt
    if lt is None:
        import importlib
        importlib.invalidate_caches()
        try:
            lt = importlib.import_module("libtorrent")
        except Exception:
            lt = None
    return lt is not None


# systémový balíček s libtorrentem pro Python podle správce balíčků
LT_PACKAGES = {"dnf": "rb_libtorrent-python3", "apt-get": "python3-libtorrent", "pacman": "libtorrent-rasterbar",
               "zypper": "python3-libtorrent-rasterbar"}


def version():
    return getattr(lt, "__version__", "") if lt else ""


class _Manager:
    """Jedna libtorrent relace + vlákno, které rozděluje alerty jednotlivým torrentům."""

    def __init__(self, state_dir):
        self.state_dir = state_dir
        os.makedirs(state_dir, exist_ok=True)
        self.lock = threading.RLock()
        self.alerts = {}                 # info-hash (str) → seznam textů pro výpis
        self.resume_done = {}            # info-hash → threading.Event
        self.seen = set()
        ver = (lt.__version__ or "2.0.0").split(".")
        fp = lt.generate_fingerprint("LT", int(ver[0]), int(ver[1]), int(ver[2] if len(ver) > 2 else 0), 0) \
            if hasattr(lt, "generate_fingerprint") else None
        cat = lt.alert.category_t
        mask = cat.error_notification | cat.status_notification | cat.tracker_notification | \
            cat.storage_notification
        sett = {
            "listen_interfaces": "0.0.0.0:6881,[::]:6881",
            "enable_dht": True, "enable_lsd": True, "enable_upnp": True, "enable_natpmp": True,
            "dht_bootstrap_nodes": DHT_NODES,
            "alert_mask": int(mask),
            "announce_to_all_trackers": True, "announce_to_all_tiers": True,
            "connections_limit": 400,
            "user_agent": f"Stahovac libtorrent/{lt.__version__}",
            "stop_tracker_timeout": 2,           # rychlé zavření programu i s nedostupnými trackery
        }
        if fp:
            sett["peer_fingerprint"] = fp
        self.ses = lt.session(sett)
        dht = os.path.join(state_dir, "dht.state")         # uzly DHT z minula → magnety startují hned
        try:
            with open(dht, "rb") as f:
                self.ses.load_state(lt.bdecode(f.read()))
        except Exception:
            pass
        self._last_dht_save = time.time()
        threading.Thread(target=self._pump, daemon=True, name="libtorrent-alerty").start()

    def _pump(self):
        while True:
            try:
                self.ses.wait_for_alert(1000)
                for a in self.ses.pop_alerts():
                    self._dispatch(a)
                if time.time() - self._last_dht_save > 300:
                    self.save_dht()
            except Exception:
                time.sleep(1)

    def _dispatch(self, a):
        h = getattr(a, "handle", None)
        ih = _ih(h) if h is not None else None
        if isinstance(a, lt.save_resume_data_alert):
            try:
                data = lt.write_resume_data_buf(a.params)
                with open(self.resume_path(ih), "wb") as f:
                    f.write(data)
            except Exception:
                pass
            ev = self.resume_done.get(ih)
            if ev:
                ev.set()
            return
        if isinstance(a, lt.save_resume_data_failed_alert):
            ev = self.resume_done.get(ih)
            if ev:
                ev.set()
            return
        if not ih:
            return
        msg = None
        if isinstance(a, (lt.tracker_error_alert, lt.tracker_warning_alert)):
            url = getattr(a, "tracker_url", None)
            url = url() if callable(url) else (url or "")
            key = (ih, url)
            if key in self.seen:                 # každý nefunkční tracker jen jednou
                return
            self.seen.add(key)
            err = ""
            try:
                err = a.error.message()
            except Exception:
                pass
            msg = f"tracker {url}: {err or a.message()[-80:]}"
        elif isinstance(a, (lt.torrent_error_alert, lt.file_error_alert)):
            msg = a.message()
        if msg:
            with self.lock:
                self.alerts.setdefault(ih, []).append(msg)

    def take_log(self, ih):
        with self.lock:
            return self.alerts.pop(ih, [])

    def resume_path(self, ih):
        return os.path.join(self.state_dir, f"{ih}.fastresume")

    def save_resume(self, h, timeout=5):
        ih = _ih(h)
        ev = threading.Event()
        self.resume_done[ih] = ev
        try:
            h.save_resume_data(lt.torrent_handle.save_info_dict)
        except Exception:
            try:
                h.save_resume_data()
            except Exception:
                return
        ev.wait(timeout)
        self.resume_done.pop(ih, None)

    def save_dht(self):
        self._last_dht_save = time.time()
        try:
            st = self.ses.save_state(lt.save_state_flags_t.save_dht_state) \
                if hasattr(lt, "save_state_flags_t") else self.ses.save_state()
            with open(os.path.join(self.state_dir, "dht.state"), "wb") as f:
                f.write(lt.bencode(st))
        except Exception:
            pass


_mgr = None
_mgr_lock = threading.Lock()


def manager(state_dir):
    global _mgr
    with _mgr_lock:
        if _mgr is None:
            _mgr = _Manager(state_dir)
        return _mgr


def _ih(h):
    try:
        ih = h.info_hashes()
        v1 = ih.v1
        return str(v1) if not v1.is_all_zeros() else str(ih.v2)
    except Exception:
        try:
            return str(h.info_hash())
        except Exception:
            return ""


def _peer_ip(p):
    ip = p.ip
    if isinstance(ip, tuple):
        return ip[0], ip[1]
    return str(ip), 0


def _client(p):
    c = p.client
    if isinstance(c, bytes):
        c = c.decode("utf-8", "replace")
    return c or ""


def _trackers(h):
    out = []
    try:
        for t in h.trackers():
            url = t.get("url", "")
            status, msg, seeds, peers = "", "", None, None
            for ep in t.get("endpoints", []) or []:
                for ihe in ep.get("info_hashes", []) or [ep]:
                    if ihe.get("message"):
                        msg = ihe["message"]
                    sc, si = ihe.get("scrape_complete", -1), ihe.get("scrape_incomplete", -1)
                    if sc is not None and sc >= 0:
                        seeds = max(seeds or 0, sc)
                    if si is not None and si >= 0:
                        peers = max(peers or 0, si)
                    if ihe.get("fails", 0):
                        status = "Chyba"
                    elif ihe.get("updating"):
                        status = status or "Ohlašuje…"
                    elif ihe.get("start_sent") or sc is not None and sc >= 0:
                        status = "Funguje" if status != "Chyba" else status
            if t.get("verified"):
                status = "Funguje"
            out.append({"url": url, "status": status or "Čeká", "seeds": seeds, "peers": peers,
                        "msg": msg[:120]})
    except Exception:
        pass
    return out


def _bitfield_hex(pieces):
    """Seznam bool → hex řetězec jako u aria2 (pro PiecesBar)."""
    out, acc, n = [], 0, 0
    for b in pieces:
        acc = (acc << 1) | (1 if b else 0)
        n += 1
        if n == 4:
            out.append("%x" % acc)
            acc, n = 0, 0
    if n:
        out.append("%x" % (acc << (4 - n)))
    return "".join(out)


def run(task, src, path, info, private, seed, out, select, limits, seq, human, emit_progress, Stopped,
        DownloadError, state_dir):
    """Stáhne torrent / magnet přes libtorrent. Signály a podrobnosti emituje stejně jako engine aria2."""
    m = manager(state_dir)
    ses = m.ses
    if path:
        ti = lt.torrent_info(path)
        atp = lt.add_torrent_params()
        atp.ti = ti
        ih_str = str(ti.info_hashes().v1) if hasattr(ti, "info_hashes") else str(ti.info_hash())
        private = private or ti.priv()
    else:
        atp = lt.parse_magnet_uri(src)
        ih_str = ""
        try:
            ih_str = str(atp.info_hashes.v1) if hasattr(atp, "info_hashes") else str(atp.info_hash)
        except Exception:
            pass
    # uložený stav z minula (navázání bez kontroly celého souboru)
    rp = m.resume_path(ih_str) if ih_str else None
    if rp and os.path.exists(rp):
        try:
            with open(rp, "rb") as f:
                saved = lt.read_resume_data(f.read())
            if saved.save_path and os.path.abspath(saved.save_path) == os.path.abspath(out):
                if path:
                    saved.ti = atp.ti
                atp = saved
                task.log.emit("libtorrent: navazuji podle uloženého stavu\n")
        except Exception:
            pass
    atp.save_path = out
    if not private:
        have = set(getattr(atp, "trackers", []) or [])
        atp.trackers = list(getattr(atp, "trackers", []) or []) + [t for t in PUBLIC_TRACKERS if t not in have]
    try:
        atp.flags &= ~lt.torrent_flags.paused
        atp.flags &= ~lt.torrent_flags.auto_managed          # vlastní fronta Stahovače, ne libtorrentu
        if seq:
            atp.flags |= lt.torrent_flags.sequential_download
    except Exception:
        pass
    # už běží stejný torrent? (např. po restartu úlohy) → odebrat a přidat znovu
    try:
        old = ses.find_torrent(lt.sha1_hash(bytes.fromhex(ih_str))) if ih_str else None
        if old is not None and old.is_valid():
            ses.remove_torrent(old)
            time.sleep(0.5)
    except Exception:
        pass
    h = ses.add_torrent(atp)
    task.log.emit(f"libtorrent {lt.__version__}: {'magnet' if not path else 'torrent'} přidán"
                  + (" · PRIVÁTNÍ (DHT, PEX a LSD vypnuté)" if private else
                     f" · DHT + PEX + LSD + {len(PUBLIC_TRACKERS)} veřejných trackerů") + "\n")
    started = time.time()
    applied_sel = False
    applied_lim = None
    meta_logged = False
    seed_start = None
    seed_ratio = float(task.opts.get("seed_ratio", 1.0) or 1.0)
    seed_minutes = int(task.opts.get("seed_minutes", 120) or 120)
    finished_ok = False
    last_scrape = 0
    swarm = {}
    scraping = threading.Event()
    try:
        while True:
            if task._stop:
                raise Stopped()
            for line in m.take_log(_ih(h)):
                task.log.emit(f"libtorrent: {line}\n")
            s = h.status()
            if s.errc.value():
                raise DownloadError(f"Torrent: {s.errc.message()}")
            lim = limits()
            if lim != applied_lim:
                h.set_download_limit(lim[0] or -1)
                h.set_upload_limit(lim[1] or -1)
                applied_lim = lim
            tif = h.torrent_file() if s.has_metadata else None
            name = s.name or (info or {}).get("name") or ""
            if s.has_metadata and not meta_logged:
                meta_logged = True
                if name and name != getattr(task, "_tname", None):
                    task._tname = name
                    task.titled.emit(task.iid, name, "Privátní torrent" if tif.priv() else "Torrent")
                if not path:
                    task.log.emit(f"Metadata magnetu stažena: {name} · {human(tif.total_size())} · "
                                  f"souborů {tif.num_files()} (za {int(time.time() - started)} s)\n")
                private = private or tif.priv()
                task.private = private
            if tif is not None and select and not applied_sel:
                pr = [0] * tif.num_files()
                for i in select:                         # čísla souborů od 1 (jako aria2)
                    if 1 <= i <= len(pr):
                        pr[i - 1] = 4
                h.prioritize_files(pr)
                applied_sel = True
            now = time.time()
            if now - last_scrape > (60 if (s.num_complete >= 0 or swarm) else 10):   # velikost roje
                last_scrape = now
                try:
                    h.scrape_tracker()
                except Exception:
                    pass
                if s.num_complete < 0 and not scraping.is_set():
                    # záloha: vlastní scrape (HTTP i UDP) na pozadí – některé trackery libtorrentu neodpoví
                    urls = [t.get("url") for t in h.trackers()][:8]
                    ihx = _ih(h)

                    def bg(urls=urls, ihx=ihx):
                        scraping.set()
                        try:
                            best = None
                            for u in urls:
                                try:
                                    r = T.scrape(u, ihx)
                                    best = {"seeds": max(r["seeds"], (best or {}).get("seeds", 0)),
                                            "peers": max(r["peers"], (best or {}).get("peers", 0))}
                                except Exception:
                                    pass
                            if best:
                                swarm.update(best)
                        finally:
                            scraping.clear()
                    threading.Thread(target=bg, daemon=True).start()
            total = s.total_wanted
            done = s.total_wanted_done
            up = max(s.all_time_upload, s.total_payload_upload)
            dls, uls = s.download_rate, s.upload_rate
            files = []
            if tif is not None:
                fs = tif.files()
                prog = h.file_progress()
                prio = h.get_file_priorities()
                for i in range(fs.num_files()):
                    files.append({"index": i + 1, "path": os.path.join(out, fs.file_path(i)),
                                  "length": fs.file_size(i), "done": prog[i] if i < len(prog) else 0,
                                  "selected": (prio[i] if i < len(prio) else 4) > 0})
            peers = []
            try:
                for p in h.get_peer_info():
                    ip, port = _peer_ip(p)
                    peers.append({"ip": ip, "port": port, "client": _client(p),
                                  "progress": p.progress * 100, "dl": p.down_speed, "ul": p.up_speed,
                                  "seeder": bool(p.flags & lt.peer_info.seed)})
            except Exception:
                pass
            sw_s = s.num_complete if s.num_complete >= 0 else swarm.get("seeds")
            sw_p = s.num_incomplete if s.num_incomplete >= 0 else swarm.get("peers")
            seeding = s.is_seeding or s.state == lt.torrent_status.seeding
            det = {
                "torrent": True, "private": bool(private), "infohash": _ih(h), "name": name,
                "total": total, "done": done, "uploaded": up, "dl": dls, "ul": uls,
                "ratio": (up / done) if done else 0.0, "seeds": s.num_seeds,
                "peers": max(0, s.num_peers - s.num_seeds), "swarm_seeds": sw_s, "swarm_peers": sw_p,
                "pieces": tif.num_pieces() if tif else 0, "piece_len": tif.piece_length() if tif else 0,
                "bitfield": _bitfield_hex(s.pieces) if tif else "", "files": files, "peer_list": peers,
                "trackers": _trackers(h), "dir": out, "elapsed": int(time.time() - started),
                "seeding": seeding, "comment": tif.comment() if tif else "",
                "created": tif.creation_date() if tif else None,
                "mode": ("multi" if tif and tif.num_files() > 1 else "single") if tif else "",
                "engine": f"libtorrent {lt.__version__}", "dht_nodes": _dht_nodes(ses),
            }
            task.details.emit(task.iid, det)
            if files:
                task.saved_path = os.path.join(out, name) if det["mode"] == "multi" else files[0]["path"]
            complete = s.has_metadata and (s.is_finished or seeding) and total > 0 and done >= total
            if complete and not finished_ok:
                finished_ok = True
                m.save_resume(h)
                if not seed:
                    break
                seed_start = time.time()
                task.seeding = True
                task.status.emit(task.iid, "Seeduje")
                task.log.emit(f"Staženo. Seeduji do poměru {seed_ratio:.1f} nebo nejdéle {seed_minutes} min\n")
            if finished_ok:
                ratio = (up / total) if total else 0
                emit_progress(100, human(uls) + "/s" if uls else "", f"poměr {ratio:.2f}", human(total))
                if ratio >= seed_ratio or time.time() - seed_start >= seed_minutes * 60:
                    task.log.emit(f"Seedování dokončeno (poměr {ratio:.2f})\n")
                    break
            elif not s.has_metadata:
                if not getattr(task, "_peerwait", False):
                    task._peerwait = True
                    task.status.emit(task.iid, "Hledám peery…")
                emit_progress(0, "", f"metadata · peerů {s.num_peers} · DHT uzlů {det['dht_nodes']}", "")
            elif s.state in (lt.torrent_status.checking_files, lt.torrent_status.checking_resume_data):
                task.status.emit(task.iid, "Kontroluji…")
                emit_progress(s.progress * 100, "", "kontrola dat", human(total))
            elif dls == 0 and s.num_peers == 0 and done < total:
                if not getattr(task, "_peerwait", False):
                    task._peerwait = True
                    task.status.emit(task.iid, "Hledám peery…")
                emit_progress(done * 100 / total if total else 0, "", "", human(total))
            else:
                if getattr(task, "_peerwait", False) or not getattr(task, "_dl_status", False):
                    task._peerwait = False
                    task._dl_status = True
                    task.status.emit(task.iid, "Stahuje")
                eta = ""
                if dls > 0 and total:
                    sec = int((total - done) / dls)
                    eta = f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}" if sec >= 3600 \
                        else f"{sec // 60}:{sec % 60:02d}"
                emit_progress(done * 100 / total if total else 0, human(dls) + "/s" if dls else "", eta,
                              human(total))
            time.sleep(1.0)
    finally:
        try:
            if h.is_valid():
                if not finished_ok:
                    h.pause()
                    m.save_resume(h)          # zastavení → příště naváže bez kontroly
                ses.remove_torrent(h)
            m.save_dht()
        except Exception:
            pass


def _dht_nodes(ses):
    try:
        return ses.status().dht_nodes
    except Exception:
        return 0


def magnet_name(src):
    return dict(urllib.parse.parse_qsl(src.split("?", 1)[-1])).get("dn", "")
