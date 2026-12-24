# Stahovač

Univerzální stahovač ve stylu JDownloaderu s přehledným GUI (PyQt6, tmavý/světlý motiv).

## Co umí stahovat
- **Videa a audio** z iPrima (s přihlášením), České televize, STVR a dalších **1800+ webů** (yt-dlp)
  – kvalita, CZ/SK dabing, titulky, celé seriály a playlisty
- **Přímé odkazy na soubory** – rychle přes **aria2c** (více spojení, navazování),
  bez něj vestavěným stahovačem (také navazuje)
- **Hostingy:** Webshare.cz (s přihlášením), Google Drive, Dropbox, OneDrive, pCloud, MediaFire, Mega
- **Torrenty a magnet odkazy** (aria2c) – veřejné i privátní (passkey, přihlášení k trackeru přes cookies,
  vypnuté DHT/PEX, seedování do nastaveného poměru kvůli hit & run)
- **Cloudová úložiště s přihlášením** (rclone): Google Drive, OneDrive, Dropbox, pCloud, Mega,
  Box, WebDAV/Nextcloud, SFTP, FTP, Samba – procházení složek a stažení souborů i celých složek

## Torrenty a magnety
Torrenty stahuje **libtorrent** (stejná knihovna jako qBittorrent), pokud je nainstalovaný. Magnety se díky DHT,
PEX, LSD a veřejným trackerům rozjedou i bez trackeru v odkazu, stav se ukládá a stahování po restartu navazuje.
Balíčky rpm, deb a Arch ho instalují automaticky jako závislost, ve Windows je přímo v instalátoru. Při spuštění bez balíčku ho okno Příprava nabídne nainstalovat. Bez libtorrentu se použije aria2. Ručně: Fedora `sudo dnf install rb_libtorrent-python3`,
Debian/Ubuntu `sudo apt install python3-libtorrent`, Arch `sudo pacman -S libtorrent-rasterbar`.
Engine lze zvolit v Nastavení → Torrenty. Privátní torrenty mají DHT, PEX i LSD vypnuté a nepřidávají se k nim žádné trackery.

## Hostingy
| Hosting | Bez účtu | S účtem |
|---|---|---|
| Webshare.cz | pomalu | přes API (VIP rychle) |
| Fastshare (.cz, .cloud) | zdarma pomalu (kód z obrázku opíšete) | jméno a heslo nebo cookies z prohlížeče, z kreditu |
| Datoid.cz | – | e-mail a heslo, oficiální API, z kreditu |
| Hellspy | – | jméno a heslo nebo cookies z prohlížeče |
| Sdílej.cz | pomalé stahování zdarma (kód z obrázku opíšete) | jméno a heslo nebo cookies z prohlížeče |
| Prehraj.to | video v nejlepší kvalitě | Premium: originální soubor |
| Rapidgator | – (captcha) | Premium přes API |
| 1fichier | zdarma (s čekáním) | Premium: do hesla API klíč |
| Google Drive, Dropbox, OneDrive, pCloud, MediaFire, Mega | ano | – |

Přihlášení se nastavuje v **Účty a přihlášení**. Nejspolehlivější je „Cookies z prohlížeče“ –
stačí být na webu hostingu přihlášený ve Firefoxu nebo Chrome.

Když hosting zdarma chce **opsat kód z obrázku**, Stahovač otevře okno s obrázkem – kód opíšete a stahování pokračuje (víc souborů čeká na opsání postupně). „Nejsem robot“ (reCAPTCHA) zatím podporované není.

## Funkce
- okno stahování ve stylu qBittorrentu: panel nástrojů, filtry podle stavu a zdroje, přehledná tabulka
  (pořadí, průběh, seedy/peery, rychlosti, zbývající čas, poměr), změna pořadí tlačítky i přetažením,
  skrývání sloupců pravým tlačítkem na hlavičce
- podrobnosti torrentu: pruh stažených kusů, trackery (stav, počty v roji), peery (klient, průběh, rychlost),
  soubory s výběrem, co stahovat
- vzhled v duchu aplikace Strážce – motivy Tmavý, Světlý a Mušle
- fronta se **souběžným stahováním**, pozastavení / pokračování, obnova fronty po restartu
- **Sběrač odkazů** – zkopírujte klidně 50 odkazů najednou a v programu stiskněte **Ctrl+V**; odkazy se
  ověří (název, velikost, dostupnost) a vybrané pošlete do fronty jedním tlačítkem
- **Odkazy ze stránky** (Ctrl+G) – najde na webu odkazy na soubory, hostingy, videa a torrenty
- **sledování schránky** – odkaz zkopírovaný v prohlížeči (Ctrl+C) se přidá sám, i když je okno na pozadí
  (KDE: přes Klipper, jiný Wayland: wl-clipboard, X11/Windows: přímo); běžné stránky se přeskočí
- **rozbalení archivů** po stažení (ZIP, RAR, 7z, tar) a volitelné smazání archivu
- přihlášení pro každou službu zvlášť (jméno a heslo, cookies z prohlížeče, cookies.txt)
- seznam podporovaných webů s vyhledáváním
- otevírání magnet odkazů z prohlížeče, přetažení odkazů a .torrent souborů do okna

## Spuštění bez instalace
- Linux: `./spustit.sh` (doinstaluje PyQt6 a yt-dlp)
- Windows: `spustit.bat`

Při prvním spuštění si Stahovač **sám stáhne chybějící nástroje** – yt-dlp, ffmpeg, aria2c, rclone a 7-Zip –
do uživatelské složky (`~/.local/share/stahovac/bin`, ve Windows `%LOCALAPPDATA%\stahovac\bin`), bez hesla.
Na Linuxu je možné je místo toho nainstalovat přes systém (dnf/apt/pacman/zypper). Kdykoli později:
Nastavení → Nástroje → **Stáhnout chybějící**. Mega vyžaduje balíček **megatools**.

## Balíčky
Po každém nahrání na GitHub se balíčky sestaví automaticky (GitHub Actions) a objeví se
v **Releases** jako verze podle `APP_VERSION` v `stahovac.py`.

Ruční sestavení:
- **Linux (.deb, .rpm):** `./build_linux.sh` → `dist/`
  (Fedora: `sudo dnf install rpm-build dpkg`, Debian/Ubuntu: `sudo apt install dpkg-dev rpm`)
- **Windows (.exe instalátor + přenosný zip):** `build_windows.bat` → `dist/`
  (potřeba Python a NSIS; yt-dlp, ffmpeg, aria2c a rclone se stáhnou a přibalí samy)

Balíčky neobsahují soubor `prihlaseni.json` – přihlášení se nastaví v menu Přihlášení.

Nastavení a fronta: `~/.config/stahovac/` (Windows: `%APPDATA%\stahovac`).
Stahujte jen obsah, ke kterému máte práva.
