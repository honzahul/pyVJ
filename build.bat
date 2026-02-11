@echo off
echo ============================================
echo  MIDI Visual Server v2 - Build
echo ============================================
echo.

REM Install PyInstaller if not present
pip install pyinstaller
if errorlevel 1 (
    echo CHYBA: pip install pyinstaller selhal
    pause
    exit /b 1
)

echo.
echo Building executable...
echo.

pyinstaller vj.spec --noconfirm

if errorlevel 1 (
    echo.
    echo CHYBA: Build selhal!
    pause
    exit /b 1
)

echo.
echo ============================================
echo  Build hotov!
echo  Vysledek: dist\MIDIVisualServer\
echo  Spustit:  dist\MIDIVisualServer\MIDIVisualServer.exe
echo ============================================
pause
