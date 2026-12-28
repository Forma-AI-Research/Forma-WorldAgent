@echo off
cd /d "%~dp0"
if not exist node_modules\vite\bin\vite.js (
  call npm.cmd ci
  if errorlevel 1 goto fail
)
if not exist dist\index.html (
  call npm.cmd run build
  if errorlevel 1 goto fail
)
node tools\preview.mjs
if errorlevel 1 goto fail
exit /b 0
:fail
pause
exit /b 1
