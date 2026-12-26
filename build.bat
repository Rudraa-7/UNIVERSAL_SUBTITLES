@echo off
rem Usage: build.bat cpu   or   build.bat gpu
setlocal
cd /d "%~dp0"
set "BUILD_VARIANT=%~1"
if "%BUILD_VARIANT%"=="" set "BUILD_VARIANT=cpu"
if /i "%BUILD_VARIANT%"=="cpu" (set "REQ=requirements.txt") else if /i "%BUILD_VARIANT%"=="gpu" (set "REQ=requirements-gpu.txt") else (
    echo Usage: build.bat [cpu^|gpu]
    exit /b 1
)
set "VENV=.venv-%BUILD_VARIANT%"
if not exist "%VENV%\Scripts\python.exe" python -m venv "%VENV%"
if errorlevel 1 exit /b 1
"%VENV%\Scripts\python.exe" -m pip install -r %REQ% "pyinstaller>=6.0"
if errorlevel 1 exit /b 1
"%VENV%\Scripts\python.exe" -m PyInstaller --noconfirm --clean subtitle_generator.spec
if errorlevel 1 exit /b 1
echo Build finished: dist\ScreenSubtitles-%BUILD_VARIANT%
