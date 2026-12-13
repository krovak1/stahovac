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

## Funkce
- okno stahování ve stylu qBittorrentu: panel nástrojů, filtry podle stavu a zdroje, přehledná tabulka
  (pořadí, průběh, seedy/peery, rychlosti, zbývající čas, poměr), změna pořadí tlačítky i přetažením,
  skrývání sloupců pravým tlačítkem na hlavičce
- podrobnosti torrentu: pruh stažených kusů, trackery (stav, počty v roji), peery (klient, průběh, rychlost),
  soubory s výběrem, co stahovat
- vzhled v duchu aplikace Strážce – motivy Tmavý, Světlý a Mušle
- fronta se **souběžným stahováním**, pozastavení / pokračování, obnova fronty po restartu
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

Doporučené nástroje: **ffmpeg** (videa), **aria2** (rychlé soubory, torrenty), **rclone** (úložiště),
**7-Zip** (RAR/7z), **megatools** (Mega). Stav zjistíte v Nápověda → Stav nástrojů.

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
