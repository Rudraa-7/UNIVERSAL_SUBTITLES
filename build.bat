@echo off
rem Build ScreenSubtitles.exe with PyInstaller. Output: dist\ScreenSubtitles\ScreenSubtitles.exe
python -m pip install -r requirements.txt pyinstaller
if errorlevel 1 exit /b 1
python -m PyInstaller --noconfirm --clean subtitle_generator.spec
if errorlevel 1 exit /b 1
echo Build finished: dist\ScreenSubtitles\ScreenSubtitles.exe
