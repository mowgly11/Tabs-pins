@echo off
REM Rebuild Commander.exe from commander.py
python -m pip install --disable-pip-version-check pyinstaller pystray pillow
python make_icon.py
python -m PyInstaller --noconfirm --clean --onefile --windowed --name Commander ^
  --icon=commander.ico ^
  --add-data "commander.ico;." ^
  --hidden-import=pystray._win32 ^
  commander.py
echo.
echo Done. The exe is at dist\Commander.exe
pause
