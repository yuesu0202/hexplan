@echo off
rem Double-click to start the hexplan in-game helper (ARAM: Mayhem augment picks).
rem Set the game to Borderless or Windowed. Close this window to stop the helper.
cd /d "%~dp0"
where uv >nul 2>nul
if errorlevel 1 (
  echo uv is not installed. Install it from https://docs.astral.sh/uv/ and run this again.
  pause
  exit /b 1
)
rem First run installs the packages (about 200 MB) and downloads the statistics; --update refreshes them
rem when a new patch is out.
uv run --extra live python -m hexplan live --update %*
pause
