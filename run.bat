@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

set "PY_VER=3.12.10"
set "REUSE_LOCAL_PY=1"

:: Mirror: Aliyun (default)
set "PY_URL=https://mirrors.aliyun.com/python-release/windows/python-%PY_VER%-embed-amd64.zip"
set "GET_PIP_URL=https://bootstrap.pypa.io/get-pip.py"
set "PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/"

:: Mirror: Huaweicloud + TUNA
:: set "PY_URL=https://mirrors.huaweicloud.com/python/%PY_VER%/python-%PY_VER%-embed-amd64.zip"
:: set "GET_PIP_URL=https://bootstrap.pypa.io/get-pip.py"
:: set "PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple"

:: Mirror: Official (uncomment to use)
:: set "PY_URL=https://www.python.org/ftp/python/%PY_VER%/python-%PY_VER%-embed-amd64.zip"
:: set "GET_PIP_URL=https://bootstrap.pypa.io/get-pip.py"
:: set "PIP_INDEX_URL=https://pypi.org/simple"

set "PYTHONUTF8=1"
set "VENV_DIR=%~dp0.venv"
set "VENV_EXE=%VENV_DIR%\Scripts\python.exe"
set "PY_DIR=%~dp0.python"
set "PY_EXE=%PY_DIR%\python.exe"
set "PY_ZIP=%PY_DIR%\python-embed.zip"
set "ENV_FILE=%~dp0env.txt"

if "%REUSE_LOCAL_PY%"=="1" if exist "%VENV_EXE%" goto :use_venv
if exist "%PY_EXE%" goto :check_pip
if not "%REUSE_LOCAL_PY%"=="1" goto :install_portable

set "SYS_PY="
python -c "import sys, venv, ensurepip; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if not errorlevel 1 set "SYS_PY=python"
if defined SYS_PY goto :create_venv
py -3 -c "import sys, venv, ensurepip; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if not errorlevel 1 set "SYS_PY=py -3"
if not defined SYS_PY goto :install_portable

:create_venv
echo [phbot] Found local Python, creating .venv...
%SYS_PY% -m venv "%VENV_DIR%"
if errorlevel 1 goto :venv_failed
"%VENV_EXE%" -m pip --version >nul 2>&1
if errorlevel 1 goto :venv_failed
goto :use_venv

:venv_failed
echo [phbot] Failed to create .venv, falling back to portable Python...
if exist "%VENV_DIR%" rmdir /s /q "%VENV_DIR%" >nul 2>&1

:install_portable
echo [phbot] Downloading portable Python %PY_VER%...
if not exist "%PY_DIR%" mkdir "%PY_DIR%"
curl.exe -fL "%PY_URL%" -o "%PY_ZIP%" || goto :fail
tar.exe -xf "%PY_ZIP%" -C "%PY_DIR%" || goto :fail
del /q "%PY_ZIP%" >nul 2>&1
> "%PY_DIR%\python312._pth" echo python312.zip
>> "%PY_DIR%\python312._pth" echo .
>> "%PY_DIR%\python312._pth" echo ..
>> "%PY_DIR%\python312._pth" echo import site

:check_pip
if exist "%PY_DIR%\Lib\site-packages\pip" goto :check_deps
echo [phbot] Installing pip into local Python...
curl.exe -fL "%GET_PIP_URL%" -o "%PY_DIR%\get-pip.py" || goto :fail
"%PY_EXE%" "%PY_DIR%\get-pip.py" --no-warn-script-location -i "%PIP_INDEX_URL%" || goto :fail
del /q "%PY_DIR%\get-pip.py" >nul 2>&1
goto :check_deps

:use_venv
set "PY_EXE=%VENV_EXE%"

:check_deps
"%PY_EXE%" -c "import botpy" >nul 2>&1
if not errorlevel 1 goto :load_env
echo [phbot] Installing dependencies...
"%PY_EXE%" -m pip install --no-warn-script-location -i "%PIP_INDEX_URL%" -r "%~dp0requirements.txt" || goto :fail

:load_env
if not exist "%ENV_FILE%" (
    echo [phbot] Missing env.txt. Create env.txt and fill QQ_BOT_APPID / QQ_BOT_SECRET.
    goto :fail
)
for /f "usebackq eol=# tokens=1,* delims==" %%A in ("%ENV_FILE%") do (
    if not "%%~A"=="" set "%%~A=%%~B"
)

echo [phbot] Starting bot...
"%PY_EXE%" "%~dp0bot.py" %*
if errorlevel 1 goto :fail
goto :eof

:fail
echo.
echo [phbot] Failed. Press any key to exit...
pause >nul
exit /b 1
