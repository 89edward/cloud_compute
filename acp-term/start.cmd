@echo off
rem Start acp-term (the local bridge for the browser workspace).
rem
rem This file is deliberately ASCII only. A Korean Windows cmd reads a UTF-8 file as
rem CP949, and the mangled bytes get run as commands. Keep it ASCII and keep the
rem chcp line below.
rem
rem The workspace screen is served by the site, not by this bridge. The site address
rem is written in when the folder is created (__WORKSPACE_URL__).
chcp 65001 >nul
setlocal
cd /d "%~dp0"

where node >nul 2>nul
if errorlevel 1 (
  echo [acp-term] Node.js is not installed. Install it from https://nodejs.org and run this again.
  pause
  exit /b 1
)

rem Node 18 or newer is required. node -v prints something like v20.11.0.
for /f "tokens=1 delims=." %%v in ('node -v') do set "NODE_MAJOR=%%v"
set "NODE_MAJOR=%NODE_MAJOR:v=%"
if not defined NODE_MAJOR goto :run
if %NODE_MAJOR% LSS 18 (
  echo [acp-term] Node.js 18 or newer is required. Installed:
  node -v
  echo [acp-term] Update Node.js at https://nodejs.org and run this again.
  pause
  exit /b 1
)

:run
if not exist node_modules (
  echo [acp-term] First run: installing packages. This may take a minute.
  call npm install --no-audit --no-fund
)

rem The bridge prints a 6-digit connection code and opens the workspace page
rem (__WORKSPACE_URL__) in the default browser. Type that code into the page.
node server.js %*
pause
