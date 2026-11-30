Unicode true
Name "CamWall Online Setup"
OutFile "CamWall-Online-Setup.exe"
InstallDir "$LOCALAPPDATA\CamWall\source-0.1.0-rc.2"
RequestExecutionLevel user
SetCompressor zlib
Page directory
Page instfiles
Section
SetOutPath "$INSTDIR"
File /r "payload\*"
FileOpen $0 "$INSTDIR\Launch-CamWall.cmd" w
FileWrite $0 '@echo off$\r$\n'
FileWrite $0 'cd /d "%~dp0"$\r$\n'
FileWrite $0 'py -3.12 -c "import sys" >nul 2>&1$\r$\n'
FileWrite $0 'if errorlevel 1 (py -3.13 packaging\online\bootstrap.py %*) else (py -3.12 packaging\online\bootstrap.py %*)$\r$\n'
FileWrite $0 'exit /b %errorlevel%$\r$\n'
FileClose $0
CreateShortCut "$DESKTOP\CamWall.lnk" "$INSTDIR\Launch-CamWall.cmd"
SectionEnd
