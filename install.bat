@echo off
setlocal EnableExtensions EnableDelayedExpansion

rem Install or update Yoink for Windows.
rem
rem Environment overrides:
rem   YOINK_HOME       install directory (default: %LOCALAPPDATA%\Yoink)
rem   YOINK_PYTHON     Python 3 command (default: py -3, then python)
rem   YOINK_REPO       GitHub repository (default: hevji/yoink)
rem   YOINK_BRANCH     branch to install (default: main)
rem   YOINK_BASE_URL   raw file base URL (useful for mirrors and testing)
rem   YOINK_SKIP_DEPS  set to skip pip install (advanced/testing only)
rem   YOINK_SKIP_PATH  set to leave the user PATH unchanged

set "REPO=%YOINK_REPO%"
if not defined REPO set "REPO=hevji/yoink"
set "BRANCH=%YOINK_BRANCH%"
if not defined BRANCH set "BRANCH=main"
set "BASE_URL=%YOINK_BASE_URL%"
if not defined BASE_URL set "BASE_URL=https://raw.githubusercontent.com/%REPO%/%BRANCH%"
set "INSTALL_DIR=%YOINK_HOME%"
if not defined INSTALL_DIR set "INSTALL_DIR=%LOCALAPPDATA%\Yoink"

set "PYTHON_CMD=%YOINK_PYTHON%"
if not defined PYTHON_CMD (
    py -3 -c "import sys" >nul 2>&1
    if not errorlevel 1 (
        set "PYTHON_CMD=py -3"
    ) else (
        set "PYTHON_CMD=python"
    )
)

%PYTHON_CMD% -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if errorlevel 1 (
    echo yoink: Python 3.10 or newer was not found.>&2
    echo Install Python from https://www.python.org/downloads/windows/ and try again.>&2
    goto :fail
)

where curl.exe >nul 2>&1
if errorlevel 1 (
    echo yoink: curl.exe is required to download Yoink.>&2
    echo It is included with Windows 10 1803 and newer.>&2
    goto :fail
)

set "STAGING=%TEMP%\yoink-install-%RANDOM%-%RANDOM%"
mkdir "%STAGING%" >nul 2>&1
if not exist "%STAGING%" (
    echo yoink: could not create a temporary directory.>&2
    goto :fail
)

echo Downloading Yoink...
call :download "%BASE_URL%/manifest.txt" "%STAGING%\manifest.txt"
if errorlevel 1 goto :fail

set "PUSHED="
pushd "%STAGING%"
set "PUSHED=1"

for /f "usebackq delims=" %%L in ("%STAGING%\manifest.txt") do (
    set "ENTRY=%%L"
    if not "!ENTRY!"=="" (
        echo !ENTRY! | findstr /r /c:"^#" >nul
        if errorlevel 1 (
            echo !ENTRY! | findstr /r /c:"^/" /c:"\.\." >nul
            if not errorlevel 1 goto :fail
            set "LOCAL_ENTRY=!ENTRY:/=\!"
            for %%D in ("!LOCAL_ENTRY!") do (
                if not "%%~pD"=="" mkdir "%%~pD" >nul 2>&1
            )
            call :download "%BASE_URL%/!ENTRY!" "!LOCAL_ENTRY!"
            if errorlevel 1 goto :fail
        )
    )
)

popd
set "PUSHED="

for %%F in (yoink.py version.txt requirements.txt) do (
    if not exist "%STAGING%\%%F" goto :fail
    for %%A in ("%STAGING%\%%F") do if %%~zA==0 goto :fail
)

%PYTHON_CMD% -c "import pathlib, py_compile, sys; [py_compile.compile(str(p), doraise=True) for p in pathlib.Path(sys.argv[1]).rglob('*.py')]" "%STAGING%"
if errorlevel 1 (
    echo yoink: the downloaded Python files are invalid.>&2
    goto :fail
)

%PYTHON_CMD% -c "import re, sys; value = open(sys.argv[1], encoding='utf-8').read().strip(); raise SystemExit(0 if re.fullmatch(r'\d+(?:\.\d+)*', value) else 1)" "%STAGING%\version.txt"
if errorlevel 1 (
    echo yoink: the downloaded version.txt is invalid.>&2
    goto :fail
)

echo Installing into %INSTALL_DIR%...
if not exist "%INSTALL_DIR%" mkdir "%INSTALL_DIR%" >nul 2>&1

if not exist "%INSTALL_DIR%\.venv\Scripts\python.exe" (
    echo Creating virtual environment...
    %PYTHON_CMD% -m venv "%INSTALL_DIR%\.venv"
    if errorlevel 1 (
        echo yoink: could not create a virtual environment.>&2
        goto :fail
    )
)
set "VENV_PYTHON=%INSTALL_DIR%\.venv\Scripts\python.exe"

if not defined YOINK_SKIP_DEPS (
    echo Installing dependencies...
    "%VENV_PYTHON%" -m pip install --quiet --disable-pip-version-check -r "%STAGING%\requirements.txt"
    if errorlevel 1 (
        echo yoink: could not install the Python dependencies.>&2
        goto :fail
    )
)

pushd "%INSTALL_DIR%"
set "PUSHED=1"

for /f "usebackq delims=" %%L in ("%STAGING%\manifest.txt") do (
    set "ENTRY=%%L"
    if not "!ENTRY!"=="" (
        echo !ENTRY! | findstr /r /c:"^#" >nul
        if errorlevel 1 (
            set "LOCAL_ENTRY=!ENTRY:/=\!"
            for %%D in ("!LOCAL_ENTRY!") do (
                if not "%%~pD"=="" mkdir "%%~pD" >nul 2>&1
            )
            copy /y "%STAGING%\!LOCAL_ENTRY!" "!LOCAL_ENTRY!.yoink-new" >nul
            if errorlevel 1 goto :fail
            move /y "!LOCAL_ENTRY!.yoink-new" "!LOCAL_ENTRY!" >nul
            if errorlevel 1 goto :fail
        )
    )
)

popd
set "PUSHED="

> "%INSTALL_DIR%\yoink.bat" echo @echo off
>> "%INSTALL_DIR%\yoink.bat" echo "%%~dp0.venv\Scripts\python.exe" "%%~dp0yoink.py" %%*

if not defined YOINK_SKIP_PATH (
    powershell -NoProfile -ExecutionPolicy Bypass -Command "$dir = [Environment]::GetEnvironmentVariable('Path','User'); if ($null -eq $dir) { $dir = '' }; if (-not (($dir -split ';' | Where-Object { $_ -ieq '%INSTALL_DIR%' }))) { [Environment]::SetEnvironmentVariable('Path', ($dir.TrimEnd(';') + ';%INSTALL_DIR%').Trim(';'), 'User') }"
    if errorlevel 1 (
        echo yoink: could not add %INSTALL_DIR% to PATH.>&2
        echo Add it manually to run 'yoink' from any directory.>&2
    )
)

echo.
echo Yoink is installed.
echo   Command: %INSTALL_DIR%\yoink.bat
echo   Files:   %INSTALL_DIR%
if not defined YOINK_SKIP_PATH (
    echo.
    echo Open a new terminal before running 'yoink'.
)
goto :success

:download
curl.exe -fsSL --retry 3 --connect-timeout 10 -o "%~2.part" "%~1"
if errorlevel 1 (
    if exist "%~2.part" del /q "%~2.part" >nul 2>&1
    echo yoink: could not download %~1>&2
    exit /b 1
)
move /y "%~2.part" "%~2" >nul
if errorlevel 1 exit /b 1
exit /b 0

:fail
if defined PUSHED popd
if defined STAGING if exist "%STAGING%" rmdir /s /q "%STAGING%" >nul 2>&1
exit /b 1

:success
if defined PUSHED popd
if defined STAGING if exist "%STAGING%" rmdir /s /q "%STAGING%" >nul 2>&1
exit /b 0
