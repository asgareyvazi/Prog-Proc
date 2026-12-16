; Prog-Proc EXE installer (B-007 / PR #11).
; Per-user install under Local AppData\Programs: no UAC, Start Menu shortcut,
; README.md and LICENSE.txt beside the executable, silent /S install and
; uninstall for the CI smoke. The application creates its workspace under the
; local app data directory at first use; the installer does not invent one.
!ifndef PRODUCT_VERSION
  !define PRODUCT_VERSION "0.0.0-dev"
!endif
!ifndef SETUP_OUTFILE
  !define SETUP_OUTFILE "dist\Prog-Proc-Setup.exe"
!endif

Name "Prog-Proc ${PRODUCT_VERSION}"
OutFile "${SETUP_OUTFILE}"
InstallDir "$LOCALAPPDATA\Programs\Prog-Proc"
InstallDirRegKey HKCU "Software\Prog-Proc" "InstallDir"
RequestExecutionLevel user
Unicode true

!include "MUI2.nsh"
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Section "Prog-Proc (required)" SEC_MAIN
  SectionIn RO
  SetOutPath $INSTDIR
  File /r "dist\Prog-Proc\*.*"
  File /oname=README.md "README.md"
  File /oname=LICENSE.txt "packaging\LICENSE.txt"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateShortCut "$SMPROGRAMS\Prog-Proc.lnk" "$INSTDIR\Prog-Proc.exe"
  WriteRegStr HKCU "Software\Prog-Proc" "InstallDir" $INSTDIR
  WriteRegStr HKCU "Software\Prog-Proc" "Version" "${PRODUCT_VERSION}"
SectionEnd

Section "Uninstall"
  Delete "$SMPROGRAMS\Prog-Proc.lnk"
  DeleteRegKey HKCU "Software\Prog-Proc"
  RMDir /r $INSTDIR
SectionEnd
