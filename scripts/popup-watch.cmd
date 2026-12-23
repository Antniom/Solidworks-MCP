@echo off
rem Hook launcher (hooks/hooks.json): runs popup_watch.py with a Python that is already there.
rem It never installs anything, and without Python it ends quietly: a hook must not get in the way.
setlocal EnableExtensions
set "PYTHONIOENCODING=utf-8"
for %%I in ("%~dp0..") do set "ROOT=%%~fI"
if defined CLAUDE_PLUGIN_DATA (set "DATA=%CLAUDE_PLUGIN_DATA%") else (set "DATA=%LOCALAPPDATA%\SolidCADWorks")

set "PYEXE="
if exist "%ROOT%\.venv\Scripts\python.exe" set "PYEXE=%ROOT%\.venv\Scripts\python.exe"
if not defined PYEXE if exist "%DATA%\venv\Scripts\python.exe" set "PYEXE=%DATA%\venv\Scripts\python.exe"
for %%C in (python "py -3" python3) do (
  if not defined PYEXE (
    for /f "delims=" %%E in ('%%~C "%~dp0pyprobe.py" 2^>nul ^<nul') do set "PYEXE=%%E"
  )
)
if not defined PYEXE exit /b 0
"%PYEXE%" "%~dp0popup_watch.py"
exit /b %ERRORLEVEL%
