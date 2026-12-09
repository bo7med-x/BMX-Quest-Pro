@echo off
chcp 65001 >nul
cd /d "%~dp0"
title BMX Quest Pro Build

for /f "usebackq delims=" %%V in (`python -c "from core.version import APP_VERSION; print(APP_VERSION)"`) do set "VER=%%V"
if "%VER%"=="" (
  echo *** Could not read the version from core\version.py ***
  pause
  exit /b 1
)

echo [1/3] Building %VER% with Nuitka...
python -m pip install -r requirements.txt nuitka
python -m nuitka --standalone --enable-plugin=pyside6 --include-qt-plugins=sensible,multimedia ^
  --windows-console-mode=disable --windows-icon-from-ico=assets\icon.ico ^
  --output-dir=build_out --output-filename=BMX ^
  --company-name=BO7MEDX --product-name="BMX Quest Pro" --file-description="BMX Quest Pro" ^
  --copyright=BO7MEDX --file-version=%VER%.0 --product-version=%VER%.0 ^
  --include-package=core --include-package=ui --include-data-dir=assets=assets ^
  --assume-yes-for-downloads --remove-output --jobs=%NUMBER_OF_PROCESSORS% main.py
if errorlevel 1 (
  echo.
  echo *** Build FAILED ***
  pause
  exit /b 1
)

set "DIST_DIR=build_out\main.dist"

dir /s /b "%DIST_DIR%\ffmpegmediaplugin.dll" >nul 2>&1
if errorlevel 1 (
  echo.
  echo *** WARNING: ffmpegmediaplugin.dll NOT in %DIST_DIR% - splash video/sound will NOT work ***
  pause
) else (
  echo [2/3] Qt multimedia plugin found
)

set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"

if exist "%ISCC%" (
  echo.
  echo [3/3] Building installer with Inno Setup...
  "%ISCC%" BMX_Setup.iss
  if errorlevel 1 (
    echo *** Installer FAILED ***
    pause
    exit /b 1
  )
  echo.
  echo Done: installer_out\BMX_Setup_%VER%.exe
  echo Attach it to a GitHub Release tagged v%VER% to publish the update.
) else (
  echo.
  echo Inno Setup not found - skipped. Open BMX_Setup.iss manually.
  echo Done: build_out\main.dist\
)
pause
