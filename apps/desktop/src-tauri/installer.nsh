; Added to the installer that Tauri makes. $INSTDIR\python, service and licences belong to the package alone.

; An older version may have files that the new one does not. They must not mix.
!macro NSIS_HOOK_PREINSTALL
  !insertmacro CheckIfAppIsRunning "$INSTDIR\${MAINBINARYNAME}.exe" "${PRODUCTNAME}"
  RMDir /r "$INSTDIR\python"
  RMDir /r "$INSTDIR\service"
  RMDir /r "$INSTDIR\licences"
!macroend

; Tauri's "Delete the application data" would delete every project of the person. They always stay.
!macro NSIS_HOOK_PREUNINSTALL
  ${If} $DeleteAppDataCheckboxState = 1
    StrCpy $DeleteAppDataCheckboxState 0
    MessageBox MB_OK|MB_ICONINFORMATION "Your projects are not deleted. They stay in this folder:$\r$\n$APPDATA\${BUNDLEID}\projects$\r$\nIf you no longer need them, delete it yourself." /SD IDOK
  ${EndIf}
!macroend

!macro NSIS_HOOK_POSTUNINSTALL
  RMDir /r "$INSTDIR\python"
  RMDir /r "$INSTDIR\service"
  RMDir /r "$INSTDIR\licences"
  RMDir "$INSTDIR"
!macroend
