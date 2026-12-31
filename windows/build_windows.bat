@echo off
REM Bouwt de Windows-app van Stemmenkast (--onedir) met PyInstaller.
REM
REM   windows\build_windows.bat            # processor (kleiner)
REM   windows\build_windows.bat cuda       # met CUDA voor een NVIDIA-kaart
REM   windows\build_windows.bat cuda dist-cuda   # en in een eigen uitvoermap
REM
REM De omgeving mag leeg zijn: dit script installeert alles zelf.
REM
REM De uitvoermap is er voor de bouwstraat: die bouwt de processor-versie en de
REM kaart-versie naast elkaar (in aparte jobs, want de twee torch-varianten
REM kunnen niet in dezelfde omgeving staan), en splitst ze daarna met
REM scripts\splits-kaart.py.
setlocal
cd /d "%~dp0.."

set SOORT=%1
if "%SOORT%"=="" set SOORT=cpu
if /I "%SOORT%"=="gpu" set SOORT=cuda
if /I "%SOORT%"=="cpu" goto :soort_ok
if /I "%SOORT%"=="cuda" goto :soort_ok
echo Onbekende soort '%SOORT%' (kies cpu of cuda).
exit /b 2
:soort_ok

set UIT=%2
if "%UIT%"=="" set UIT=dist

if "%PYTHON%"=="" set PYTHON=python
echo === Python ===
%PYTHON% -V || exit /b 1

REM De index-url bepaalt of torch een grafische kaart kan gebruiken.
REM cu130 (CUDA 13) is nodig voor de nieuwste kaarten: de RTX 50-serie is
REM sm_120, en cu126 kent die architectuur niet eens -- dan klapt de app erop
REM met "no kernel image is available for execution". Kan torch de kaart niet
REM gebruiken, dan rekent de app gewoon op de processor.
if /I "%SOORT%"=="cuda" (
  set TORCH_INDEX=https://download.pytorch.org/whl/cu130
) else (
  set TORCH_INDEX=https://download.pytorch.org/whl/cpu
)

echo === Bibliotheken (%SOORT%) ===
%PYTHON% -m pip install --upgrade pip wheel setuptools || exit /b 1
%PYTHON% -m pip install --index-url %TORCH_INDEX% torch torchaudio || exit /b 1
%PYTHON% -m pip install numpy soundfile demucs imageio-ffmpeg pyinstaller || exit /b 1
REM pywebview + pythonnet: daarmee opent de app een eigen venster met WebView2
REM in plaats van de browser. Ontbreekt WebView2 op de pc van de gebruiker, dan
REM valt de app zelf terug op de browser -- zie _eigen_venster() in
REM windows\stemmenkast_app.py.
%PYTHON% -m pip install pywebview pythonnet || exit /b 1
%PYTHON% -m pip install --no-deps "deformer @ git+https://github.com/facebookresearch/DeFormer.git@main" || exit /b 1

%PYTHON% -c "import torch; print('torch', torch.__version__, 'cuda', torch.version.cuda)"

echo === Bouwen ===
REM --onedir en niet --onefile: een een-bestand-exe van dit formaat (torch!)
REM duurt minuten bij elke start en kan zichzelf niet vervangen.
set ICON=
if exist "public\favicon.ico" set ICON=--icon "public\favicon.ico"

REM De CUDA-bibliotheken van NVIDIA zitten in losse pakketten; die moeten er
REM expliciet bij, anders start de app wel maar vindt hij zijn kaart niet.
set NVIDIA=
if /I "%SOORT%"=="cuda" set NVIDIA=--collect-binaries nvidia

%PYTHON% -m PyInstaller --noconfirm --clean --onedir --windowed --name "Stemmenkast" ^
  --distpath "%UIT%" ^
  %ICON% ^
  --add-data "public;public" ^
  --add-data "worker;worker" ^
  --collect-binaries imageio_ffmpeg ^
  --collect-all deformer ^
  --collect-all demucs ^
  --collect-all webview ^
  --collect-all clr_loader ^
  --collect-all pythonnet ^
  --hidden-import clr ^
  %NVIDIA% ^
  --hidden-import paden ^
  --hidden-import engines ^
  --hidden-import modellen ^
  windows\stemmenkast_app.py
if errorlevel 1 exit /b 1

if not exist "%UIT%\Stemmenkast\Stemmenkast.exe" (
  echo De exe is niet gebouwd in %UIT%.
  exit /b 1
)

REM Wat bewezen niet nodig is eruit: dat scheelt ruim 100 MB in de ZIP. Alleen
REM bij de cuda-variant, want alleen daar zitten die bibliotheken in. versmal.py
REM controleert daarna dat alles wat torch bij het laden eist er nog is.
if /I "%SOORT%"=="cuda" (
  %PYTHON% scripts\versmal.py "%UIT%\Stemmenkast" || exit /b 1
)

echo Klaar: %UIT%\Stemmenkast\Stemmenkast.exe (%SOORT%)
endlocal
