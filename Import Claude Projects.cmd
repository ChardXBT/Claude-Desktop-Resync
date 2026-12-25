@echo off
rem Quit Claude first. Optional: drop claude.ai data export .zip files onto this file.
py "%~dp0resync.py" --enable-import
py "%~dp0resync.py" --import-projects %*
echo.
pause
