@echo off
rem Builds dist\YNA-SSD-Scrubber.exe. First run: python -m pip install -r requirements.txt
cd /d "%~dp0"
python -m PyInstaller --noconfirm --clean --onefile --console --name YNA-SSD-Scrubber ^
  --icon packaging\icon.ico --version-file packaging\version_info.txt ^
  --add-data "yna_scrubber\templates;yna_scrubber\templates" --add-data "yna_scrubber\data;yna_scrubber\data" ^
  --collect-submodules winrt --exclude-module tkinter --exclude-module numpy --exclude-module PIL run.py || exit /b 1
rem The same program as a folder, for PCs whose antivirus dislikes single-file programs.
python -m PyInstaller --noconfirm --clean --onedir --console --name YNA-SSD-Scrubber --distpath build\folder ^
  --icon packaging\icon.ico --version-file packaging\version_info.txt ^
  --add-data "yna_scrubber\templates;yna_scrubber\templates" --add-data "yna_scrubber\data;yna_scrubber\data" ^
  --collect-submodules winrt --exclude-module tkinter --exclude-module numpy --exclude-module PIL run.py || exit /b 1
powershell -NoProfile -Command "Compress-Archive -Force build\folder\YNA-SSD-Scrubber dist\YNA-SSD-Scrubber-folder.zip"
