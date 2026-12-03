; Glowbeat installer: per user, no admin rights needed.
Unicode true
!include "MUI2.nsh"
!include "FileFunc.nsh"

!define APPNAME "Glowbeat"
!ifndef VERSION
  !define VERSION "3.1.0"
!endif
!define UNINST_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\Glowbeat"
; packaging\build.ps1 stages the app outside OneDrive and passes these in
!ifndef BUILD_DIR
  !define BUILD_DIR "..\build\Glowbeat"
!endif
!ifndef OUT_DIR
  !define OUT_DIR "."
!endif

Name "${APPNAME}"
OutFile "${OUT_DIR}\Glowbeat Setup ${VERSION}.exe"
InstallDir "$LOCALAPPDATA\Programs\Glowbeat"
InstallDirRegKey HKCU "${UNINST_KEY}" "InstallLocation"
RequestExecutionLevel user
SetCompressor /SOLID lzma
SetCompressorDictSize 64
BrandingText "Glowbeat ${VERSION}"
VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "Glowbeat"
VIAddVersionKey "FileDescription" "Glowbeat Setup"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "ProductVersion" "${VERSION}"
VIAddVersionKey "LegalCopyright" "Glowbeat"

!define MUI_ICON "glowbeat.ico"
!define MUI_UNICON "glowbeat.ico"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TITLE "Glowbeat ${VERSION}"
!define MUI_WELCOMEPAGE_TEXT "Glowbeat opens a full screen window that follows the music you play in Apple Music, Spotify, YouTube Music, Amazon Music, TIDAL, Deezer or SoundCloud: a moving wallpaper in the album's colors, light along the edges, the artist's albums or synced lyrics, and your queue.$\r$\n$\r$\nPress F11 or Esc to leave full screen.$\r$\n$\r$\nIf an older Glowbeat is running, setup closes it and keeps your settings."
!define MUI_FINISHPAGE_RUN "$INSTDIR\Glowbeat.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Start Glowbeat"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

!macro StopGlowbeat
  nsExec::Exec 'taskkill /F /IM Glowbeat.exe'
  ; the older script based Glowbeat ran inside pythonw.exe
  nsExec::Exec `powershell -NoProfile -NonInteractive -Command "Get-CimInstance Win32_Process | Where-Object { $$_.Name -eq 'pythonw.exe' -and $$_.CommandLine -like '*run_glowbeat.pyw*' } | ForEach-Object { Stop-Process -Id $$_.ProcessId -Force }"`
  Sleep 800
!macroend

Section "Glowbeat" SecMain
  SetShellVarContext current
  !insertmacro StopGlowbeat
  ; a clean copy of the program files (settings live elsewhere and stay)
  RMDir /r "$INSTDIR\runtime"
  RMDir /r "$INSTDIR\app"
  SetOutPath "$INSTDIR"
  File /r "${BUILD_DIR}\*.*"
  WriteUninstaller "$INSTDIR\Uninstall Glowbeat.exe"

  CreateShortcut "$SMPROGRAMS\Glowbeat.lnk" "$INSTDIR\Glowbeat.exe" "" "$INSTDIR\Glowbeat.exe" 0 SW_SHOWNORMAL "" "A full screen window that follows your music"

  WriteRegStr HKCU "${UNINST_KEY}" "DisplayName" "Glowbeat"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINST_KEY}" "Publisher" "Glowbeat"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayIcon" "$INSTDIR\Glowbeat.exe"
  WriteRegStr HKCU "${UNINST_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINST_KEY}" "UninstallString" '"$INSTDIR\Uninstall Glowbeat.exe"'
  WriteRegStr HKCU "${UNINST_KEY}" "QuietUninstallString" '"$INSTDIR\Uninstall Glowbeat.exe" /S'
  WriteRegDWORD HKCU "${UNINST_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINST_KEY}" "NoRepair" 1
  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
  WriteRegDWORD HKCU "${UNINST_KEY}" "EstimatedSize" "$0"

  ; check the new copy really starts: every library loads and every view can draw
  DetailPrint "Checking that Glowbeat starts..."
  CreateDirectory "$LOCALAPPDATA\Glowbeat"
  ExecWait '"$INSTDIR\Glowbeat.exe" --selftest "$LOCALAPPDATA\Glowbeat\selftest.txt"' $0
  StrCmp $0 "0" checked
    MessageBox MB_OK|MB_ICONEXCLAMATION "Glowbeat was installed, but its startup check found a problem (code $0).$\r$\n$\r$\nA report was saved to $LOCALAPPDATA\Glowbeat\selftest.txt"
  checked:

  ; remove the older script based install (its private Python and app copy), keep settings
  IfFileExists "$LOCALAPPDATA\Glowbeat\venv\*.*" 0 +3
    RMDir /r "$LOCALAPPDATA\Glowbeat\venv"
    RMDir /r "$LOCALAPPDATA\Glowbeat\app"
SectionEnd

Section "Uninstall"
  SetShellVarContext current
  !insertmacro StopGlowbeat
  Delete "$SMPROGRAMS\Glowbeat.lnk"
  DeleteRegKey HKCU "${UNINST_KEY}"
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "Glowbeat"
  RMDir /r "$INSTDIR"
  IfSilent done
  MessageBox MB_YESNO|MB_ICONQUESTION "Also remove your Glowbeat settings, stickers and saved lyrics?" IDNO done
    RMDir /r "$LOCALAPPDATA\Glowbeat"
  done:
SectionEnd
