@echo off
rem ---------------------------------------------------------------------------
rem  py-LAMP - prepara Bin\LAMP: pannello compilato e server
rem
rem  Uso:  build.bat [cartella degli zip ufficiali]
rem
rem  Uscita: py-LAMP\build\LAMP della cartella del progetto (N:\py-PortaPack
rem  Project o la variabile PYPORTAPACK_PROJECT), altrimenti dist\LAMP.
rem  Gli zip richiesti e le loro impronte sono in tools\bin.ini.
rem ---------------------------------------------------------------------------
setlocal EnableExtensions
cd /d "%~dp0"
set "PY=py -3.14"
if defined PY_BUILD_PYTHON set "PY=%PY_BUILD_PYTHON%"
%PY% -c "import sys" >nul 2>&1 || (
    echo [ERRORE] Python 3.14 a 64 bit non trovato.
    exit /b 1
)
set "PROJECT=N:\py-PortaPack Project"
if defined PYPORTAPACK_PROJECT set "PROJECT=%PYPORTAPACK_PROJECT%"
set "OUT=%CD%\dist"
set "WORK=%CD%\build"
set "ZIPS=%~1"
if exist "%PROJECT%\" (
    set "OUT=%PROJECT%\py-LAMP\build"
    set "WORK=%PROJECT%\py-LAMP\work"
    if "%~1"=="" set "ZIPS=%PROJECT%\py-PP Downloads\LAMP"
)
if exist "%OUT%\LAMP\" (
    echo [ERRORE] Esiste gia': "%OUT%\LAMP". Spostala o eliminala e riprova.
    exit /b 1
)
set "VENV=.venv-build"
if not exist "%VENV%\Scripts\python.exe" (
    %PY% -m venv "%VENV%" || exit /b 1
)
"%VENV%\Scripts\python.exe" -m pip install --quiet -r requirements-build.txt || exit /b 1

echo Test...
"%VENV%\Scripts\python.exe" -B -m unittest -q || (
    echo [ERRORE] Test falliti: compilazione annullata.
    exit /b 1
)
echo Pannello...
"%VENV%\Scripts\python.exe" -m PyInstaller --noconfirm --clean --windowed --noupx --onedir ^
 --name py-LAMP --contents-directory pannello --icon "%CD%\icon\default.ico" ^
 --version-file "%CD%\version_info.txt" --add-data "%CD%\py_lamp\data;py_lamp\data" ^
 --exclude-module tkinter --workpath "%WORK%" --specpath "%WORK%" ^
 --distpath "%OUT%\pannello" pylamp.py || exit /b 1
if exist "%OUT%\pannello\py-LAMP\pannello\PySide6\opengl32sw.dll" del "%OUT%\pannello\py-LAMP\pannello\PySide6\opengl32sw.dll"

echo Server...
"%VENV%\Scripts\python.exe" -B tools\make_bin.py "%ZIPS%" "%OUT%\LAMP" || exit /b 1
xcopy "%OUT%\pannello\py-LAMP" "%OUT%\LAMP" /E /I /Q /Y >nul || exit /b 1
rmdir /s /q "%OUT%\pannello"
xcopy recipes "%OUT%\LAMP\recipes" /E /I /Q /Y >nul || exit /b 1
copy /y LICENSE "%OUT%\LAMP\LICENSE" >nul
copy /y LICENZE.txt "%OUT%\LAMP\LICENZE.txt" >nul
for %%F in (README.md README.en.md) do copy /y %%F "%OUT%\LAMP\%%F" >nul
echo Fatto: "%OUT%\LAMP"
