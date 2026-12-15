' Launches the app with pythonw (which has no console window of its own),
' and runs it via WScript instead of a .bat/.cmd file, so nothing ever
' flashes up on screen at all — not even briefly.
Option Explicit
Dim WshShell, FSO, scriptDir, appPath

Set WshShell = CreateObject("WScript.Shell")
Set FSO = CreateObject("Scripting.FileSystemObject")
scriptDir = FSO.GetParentFolderName(WScript.ScriptFullName)
appPath = scriptDir & "\_app\Overlay_Hint.pyw"

On Error Resume Next
WshShell.Run "pythonw.exe """ & appPath & """", 0, False
If Err.Number <> 0 Then
    MsgBox "Python isn't installed on this computer yet." & vbCrLf & vbCrLf & _
           "That's a free program this needs to run." & vbCrLf & vbCrLf & _
           "1. Go to https://www.python.org/downloads/" & vbCrLf & _
           "2. Download and run the installer" & vbCrLf & _
           "3. On the very first install screen, check the box that says" & vbCrLf & _
           "    ""Add python.exe to PATH""" & vbCrLf & _
           "4. Once it finishes installing, double-click this file again", _
           vbExclamation, "Chess Hints — Python needed first"
End If
