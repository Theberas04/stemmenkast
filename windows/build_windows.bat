@echo off
REM Bouwt de Windows-app van Stemmenkast (--onedir) met PyInstaller.
REM
REM Draaien vanuit de projectmap:  windows\build_windows.bat
REM De omgeving mag leeg zijn: dit script installeert alles zelf.
setlocal
cd /d "%~dp0.."

if "%PYTHON%"=="" set PYTHON=python
echo === Python ===
%PYTHON% -V || exit /b 1

echo === Bibliotheken ===
%PYTHON% -m pip install --upgrade pip wheel setuptools || exit /b 1
%PYTHON% -m pip install --index-url https://download.pytorch.org/whl/cpu torch torchaudio || exit /b 1
%PYTHON% -m pip install numpy soundfile demucs imageio-ffmpeg pyinstaller || exit /b 1
%PYTHON% -m pip install --no-deps "deformer @ git+https://github.com/facebookresearch/DeFormer.git@main" || exit /b 1

echo === Bouwen ===
REM --onedir en niet --onefile: een een-bestand-exe van dit formaat (torch!)
REM duurt minuten bij elke start en kan zichzelf niet vervangen.
set ICON=
if exist "public\favicon.ico" set ICON=--icon "public\favicon.ico"

%PYTHON% -m PyInstaller --noconfirm --clean --onedir --windowed --name "Stemmenkast" ^
  %ICON% ^
  --add-data "public;public" ^
  --add-data "worker;worker" ^
  --collect-binaries imageio_ffmpeg ^
  --collect-all deformer ^
  --collect-all demucs ^
  --hidden-import paden ^
  --hidden-import engines ^
  --hidden-import modellen ^
  windows\stemmenkast_app.py
if errorlevel 1 exit /b 1

if not exist "dist\Stemmenkast\Stemmenkast.exe" (
  echo De exe is niet gebouwd.
  exit /b 1
)
echo Klaar: dist\Stemmenkast\Stemmenkast.exe
endlocal
