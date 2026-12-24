@echo off
REM Stahovac - sestaveni .exe a instalatoru pro Windows
REM Potreba: Python 3, internet (stahne yt-dlp, ffmpeg, aria2c, rclone), NSIS (winget install NSIS.NSIS)
setlocal enabledelayedexpansion
cd /d "%~dp0"

set PY=
REM na GitHubu pouzit Python z actions/setup-python (spoustec py by vzal nejnovejsi, pro ktery chybi libtorrent)
if defined CI where python >nul 2>nul && set PY=python
if not defined PY where py >nul 2>nul && set PY=py
if not defined PY where python >nul 2>nul && set PY=python
if not defined PY (
    echo Python neni nainstalovany. https://www.python.org/
    if not defined CI pause
    exit /b 1
)

for /f "tokens=2 delims==" %%v in ('findstr /b "APP_VERSION" stahovac.py') do set VERSION=%%~v
set VERSION=%VERSION: =%
set VERSION=%VERSION:"=%
echo == Stahovac %VERSION% ==

echo.
echo [1/5] Instaluji PyInstaller a PyQt6...
%PY% -m pip install -q -U pyinstaller PyQt6 || goto :err
REM libtorrent: lepsi torrenty a magnety (kdyz chybi, pouzije se aria2)
%PY% -m pip install -q -U libtorrent || echo libtorrent se nepodarilo nainstalovat - torrenty pojedou pres aria2
%PY% -c "import libtorrent; print('libtorrent', libtorrent.__version__)"
if errorlevel 1 if defined CI (
    echo libtorrent chybi - sestaveni na GitHubu ho vyzaduje.
    goto :err
)

echo [2/5] Stahuji yt-dlp.exe...
if not exist build\bin mkdir build\bin
curl -L --fail -o build\bin\yt-dlp.exe https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe || goto :err

echo [3/5] Stahuji ffmpeg, aria2c a rclone...
if not exist build\bin\aria2c.exe (
    curl -L --fail -o build\aria2.zip https://github.com/aria2/aria2/releases/download/release-1.37.0/aria2-1.37.0-win-64bit-build1.zip || goto :err
    powershell -NoProfile -Command "Expand-Archive -Force 'build\aria2.zip' 'build\aria2'" || goto :err
    for /r build\aria2 %%f in (aria2c.exe) do if exist "%%f" copy /y "%%f" build\bin\ >nul
)
if not exist build\bin\rclone.exe (
    curl -L --fail -o build\rclone.zip https://downloads.rclone.org/rclone-current-windows-amd64.zip || goto :err
    powershell -NoProfile -Command "Expand-Archive -Force 'build\rclone.zip' 'build\rclone'" || goto :err
    for /r build\rclone %%f in (rclone.exe) do if exist "%%f" copy /y "%%f" build\bin\ >nul
)
if not exist build\bin\ffmpeg.exe (
    curl -L --fail -o build\ffmpeg.zip https://github.com/yt-dlp/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip || goto :err
    powershell -NoProfile -Command "Expand-Archive -Force 'build\ffmpeg.zip' 'build\ffmpeg'" || goto :err
    for /r build\ffmpeg %%f in (ffmpeg.exe ffprobe.exe) do if exist "%%f" copy /y "%%f" build\bin\ >nul
)
if not exist build\bin\ffmpeg.exe (
    echo ffmpeg.exe se nepodarilo ziskat.
    goto :err
)

echo [4/5] Sestavuji aplikaci (PyInstaller)...
if exist "dist\Stahovac" rmdir /s /q "dist\Stahovac"
%PY% -m PyInstaller --noconfirm --clean --windowed --name "Stahovac" ^
    --icon "%CD%\packaging\icon.ico" --add-data "%CD%\weby.json;." ^
    --exclude-module yt_dlp --hidden-import libtorrent --distpath dist --workpath build\pyi --specpath build ^
    stahovac.py || goto :err
echo Kontrola hotove aplikace (--self-test)...
if exist build\selftest.txt del build\selftest.txt
start "" /wait "dist\Stahovac\Stahovac.exe" --self-test "%CD%\build\selftest.txt"
if exist build\selftest.txt type build\selftest.txt
if defined CI (
    findstr /c:"libtorrent" build\selftest.txt | findstr /c:" OK" >nul || (
        echo libtorrent se v hotove aplikaci nenacetl.
        goto :err
    )
)
copy /y build\bin\yt-dlp.exe  "dist\Stahovac\" >nul
copy /y build\bin\ffmpeg.exe  "dist\Stahovac\" >nul
if exist build\bin\ffprobe.exe copy /y build\bin\ffprobe.exe "dist\Stahovac\" >nul
if exist build\bin\aria2c.exe copy /y build\bin\aria2c.exe "dist\Stahovac\" >nul
if exist build\bin\rclone.exe copy /y build\bin\rclone.exe "dist\Stahovac\" >nul

REM prenosna verze (zip)
powershell -NoProfile -Command "Compress-Archive -Force 'dist\Stahovac' 'dist\Stahovac-%VERSION%-portable.zip'"

echo [5/5] Vytvarim instalator (NSIS)...
set MAKENSIS=
where makensis >nul 2>nul && set MAKENSIS=makensis
if not defined MAKENSIS if exist "%ProgramFiles(x86)%\NSIS\makensis.exe" set MAKENSIS="%ProgramFiles(x86)%\NSIS\makensis.exe"
if not defined MAKENSIS if exist "%ProgramFiles%\NSIS\makensis.exe" set MAKENSIS="%ProgramFiles%\NSIS\makensis.exe"
if not defined MAKENSIS (
    echo NSIS nenalezen - instalator se nevytvori. Nainstalujte: winget install NSIS.NSIS
    echo Prenosna verze je hotova: dist\Stahovac-%VERSION%-portable.zip
    if defined CI exit /b 1
    pause
    exit /b 0
)
%MAKENSIS% /V2 /DVERSION=%VERSION% packaging\installer.nsi || goto :err

echo.
echo Hotovo:
echo   dist\Stahovac-Setup-%VERSION%.exe
echo   dist\Stahovac-%VERSION%-portable.zip
if not defined CI pause
exit /b 0

:err
echo.
echo *** Sestaveni selhalo ***
if not defined CI pause
exit /b 1
