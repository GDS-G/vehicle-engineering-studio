; Added to the installer that Tauri makes. Of the chosen folder, only python, service and licences may be
; deleted, and only if they belong to an earlier version of this program.

!define VES_OLD "$INSTDIR\ves-old"

; Says why nothing was changed, and ends. A silent run ends with code 2.
!macro VES_STOP TEXT
  MessageBox MB_OK|MB_ICONSTOP "${TEXT}" /SD IDOK
  SetErrorLevel 2
  Quit
!macroend

; The service and a running job end shortly after the window. All of them run python.exe, and Windows lets
; nobody open a running program for writing. So this either waits for them or changes nothing at all.
!macro VES_REMOVE_FILES
  RMDir /r "${VES_OLD}"
  ${If} ${FileExists} "$INSTDIR\python\*.*"
    Push $0
    Push $1
    StrCpy $0 0
    ${Do}
      ClearErrors
      ${If} ${FileExists} "$INSTDIR\python\python.exe"
        FileOpen $1 "$INSTDIR\python\python.exe" a
        ${IfNot} ${Errors}
          FileClose $1
        ${EndIf}
      ${EndIf}
      ${IfNot} ${Errors}
        ; Renamed first, so that files which cannot be deleted never mix with the new ones.
        Rename "$INSTDIR\python" "${VES_OLD}"
        ${IfNot} ${Errors}
          ${ExitDo}
        ${EndIf}
      ${EndIf}
      IntOp $0 $0 + 1
      ${If} $0 > 60
        !insertmacro VES_STOP "${PRODUCTNAME} is still working, so nothing was changed. Wait until it has ended, or restart the computer, and try again."
      ${EndIf}
      Sleep 500
    ${Loop}
    Pop $1
    Pop $0
    RMDir /r "${VES_OLD}"
  ${EndIf}
  RMDir /r "$INSTDIR\service"
  RMDir /r "$INSTDIR\licences"
!macroend

!macro NSIS_HOOK_PREINSTALL
  ${If} ${FileExists} "$INSTDIR\${MAINBINARYNAME}.exe"
    ; An older version may have files that the new one does not. They must not mix.
    !insertmacro CheckIfAppIsRunning "$INSTDIR\${MAINBINARYNAME}.exe" "${PRODUCTNAME}"
    !insertmacro VES_REMOVE_FILES
  ${ElseIf} ${FileExists} "$INSTDIR\python\*.*"
  ${OrIf} ${FileExists} "$INSTDIR\service\*.*"
  ${OrIf} ${FileExists} "$INSTDIR\licences\*.*"
    !insertmacro VES_STOP "This folder already has a folder named python, service or licences that may be yours:$\r$\n$INSTDIR$\r$\nNothing was changed. Run the installer again and choose an empty folder."
  ${EndIf}
!macroend

; Tauri's "Delete the application data" would delete every project of the person. They always stay.
!macro NSIS_HOOK_PREUNINSTALL
  ${If} $DeleteAppDataCheckboxState = 1
    StrCpy $DeleteAppDataCheckboxState 0
    MessageBox MB_OK|MB_ICONINFORMATION "Your projects are not deleted. They stay in this folder:$\r$\n$APPDATA\${BUNDLEID}\projects$\r$\nIf you no longer need them, delete it yourself." /SD IDOK
  ${EndIf}
  !insertmacro CheckIfAppIsRunning "$INSTDIR\${MAINBINARYNAME}.exe" "${PRODUCTNAME}"
  !insertmacro VES_REMOVE_FILES
!macroend
