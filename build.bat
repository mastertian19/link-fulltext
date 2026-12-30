@echo off
cd /d "%~dp0"
python build.py
if errorlevel 1 (
  echo BUILD FAILED
  exit /b 1
)
echo BUILD OK: dist\链接全文提取.exe
