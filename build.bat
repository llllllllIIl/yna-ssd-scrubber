@echo off
rem Builds dist\YNA-SSD-Scrubber.exe. First run: python -m pip install -r requirements.txt
cd /d "%~dp0"
python -m PyInstaller --noconfirm --clean --onefile --console --name YNA-SSD-Scrubber ^
  --icon packaging\icon.ico --version-file packaging\version_info.txt ^
  --add-data "yna_scrubber\templates;yna_scrubber\templates" run.py
