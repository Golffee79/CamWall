Unicode true
!include "MUI2.nsh"
Name "CamWall"
OutFile "CamWall-Online-Setup.exe"
InstallDir "$LOCALAPPDATA\CamWall\source-0.1.0-rc.2"
RequestExecutionLevel user
SetCompressor zlib
!define MUI_ICON "payload\packaging\online\camwall.ico"
!define MUI_UNICON "payload\packaging\online\camwall.ico"
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"
Section
SetShellVarContext current
SetOutPath "$INSTDIR"
File /r "payload\*"
Delete "$INSTDIR\Launch-CamWall.cmd"
WriteUninstaller "$INSTDIR\Uninstall.exe"
CreateDirectory "$SMPROGRAMS\CamWall Online"
CreateShortCut "$DESKTOP\CamWall.lnk" "$INSTDIR\CamWall.exe"
CreateShortCut "$SMPROGRAMS\CamWall Online\CamWall.lnk" "$INSTDIR\CamWall.exe"
WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\CamWallOnline" "DisplayName" "CamWall Online"
WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\CamWallOnline" "DisplayVersion" "0.1.0-rc.2"
WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\CamWallOnline" "DisplayIcon" "$INSTDIR\CamWall.exe"
WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\CamWallOnline" "UninstallString" '"$INSTDIR\Uninstall.exe"'
SectionEnd
Section "Uninstall"
SetShellVarContext current
Delete "$DESKTOP\CamWall.lnk"
Delete "$SMPROGRAMS\CamWall Online\CamWall.lnk"
RMDir "$SMPROGRAMS\CamWall Online"
!include "uninstall.nsh"
Delete "$INSTDIR\Uninstall.exe"
RMDir "$INSTDIR"
DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\CamWallOnline"
SectionEnd
