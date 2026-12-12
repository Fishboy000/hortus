' Hortus silent launcher (ASCII only, CRLF).
' Shortcut -> wscript.exe (GUI host) -> launch.vbs -> pythonw.exe -> main.py
'
' 2026-11-09: the run.bat / cmd.exe layer was removed from the normal path.
' A hidden console can still flash on some Win11 terminals (Windows Terminal
' is the default console host), so the only reliable fix is to never create
' one: pythonw.exe is a GUI-subsystem executable and needs no console at all.
' run.bat stays as a manual / maintenance entry (visible output for rebuilds).
'
' venv self-healing is still here, in VBScript: if .venv is missing or its
' python no longer runs, a Python is detected and the venv is rebuilt with
' hidden child processes. That rare path may create a hidden conhost, but no
' visible window; the everyday path creates none at all.
Option Explicit

Dim sh, fso, root, venvDir, venvPy, venvPyC, pyCmd, rc

Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
root = fso.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = root

venvDir = root & "\.venv"
venvPy = venvDir & "\Scripts\pythonw.exe"
venvPyC = venvDir & "\Scripts\python.exe"

If Not VenvUsable() Then
    pyCmd = FindPython()
    If pyCmd = "" Then
        MsgBox "Hortus cannot find a usable Python 3.11+." & vbCrLf & _
               "Install Python, or run run.bat manually to rebuild .venv.", _
               16, "Hortus"
        WScript.Quit 1
    End If
    If fso.FolderExists(venvDir) Then
        On Error Resume Next
        fso.DeleteFolder venvDir, True
        If Err.Number <> 0 Then
            MsgBox "Cannot remove the broken .venv folder." & vbCrLf & _
                   "Close Hortus, delete .venv, then run run.bat.", _
                   16, "Hortus"
            WScript.Quit 1
        End If
        On Error GoTo 0
    End If
    rc = sh.Run(pyCmd & " -m venv " & Q(venvDir), 0, True)
    If rc <> 0 Or Not fso.FileExists(venvPyC) Then
        MsgBox "Failed to rebuild .venv (exit " & rc & ")." & vbCrLf & _
               "Run run.bat manually to see the error.", 16, "Hortus"
        WScript.Quit 1
    End If
    rc = sh.Run(Q(venvPyC) & " -m pip install -r " & Q(root & "\requirements.txt"), 0, True)
    If rc <> 0 Then
        MsgBox "Failed to install dependencies (exit " & rc & ")." & vbCrLf & _
               "Run run.bat manually to see the error.", 16, "Hortus"
        WScript.Quit 1
    End If
End If

If Not fso.FileExists(venvPy) Then
    MsgBox "Missing " & venvPy & vbCrLf & "Run run.bat manually.", _
           16, "Hortus"
    WScript.Quit 1
End If

' No .bat, no cmd.exe, no console: pythonw.exe runs main.py in the GUI subsystem.
sh.Run Q(venvPy) & " " & Q(root & "\main.py") & " --window", 1, False
WScript.Quit 0


Function Q(s)
    Q = Chr(34) & s & Chr(34)
End Function


Function VenvUsable()
    VenvUsable = False
    If Not fso.FileExists(venvPy) Then Exit Function
    If Not fso.FileExists(venvPyC) Then Exit Function
    ' pythonw is GUI-subsystem: this probe creates neither console nor window.
    ' It also avoids parsing pyvenv.cfg (whose home path may be non-ASCII).
    If Not ProbeOk(Q(venvPy) & " -c ""import sys""") Then Exit Function
    VenvUsable = True
End Function


Function FindPython()
    Dim sysRoot, p
    FindPython = ""
    sysRoot = sh.ExpandEnvironmentStrings("%SystemRoot%")
    If fso.FileExists(sysRoot & "\py.exe") Then
        If ProbeOk(Q(sysRoot & "\py.exe") & " -3.11 -c ""import sys""") Then
            FindPython = Q(sysRoot & "\py.exe") & " -3.11"
            Exit Function
        End If
        If ProbeOk(Q(sysRoot & "\py.exe") & " -3 -c ""import sys""") Then
            FindPython = Q(sysRoot & "\py.exe") & " -3"
            Exit Function
        End If
    End If
    If ProbeOk("python -c ""import sys""") Then
        FindPython = "python"
        Exit Function
    End If
    p = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\Programs\WorkBuddy\resources\app.asar.unpacked\resources\python\python.exe"
    If fso.FileExists(p) Then
        FindPython = Q(p)
        Exit Function
    End If
    p = sh.ExpandEnvironmentStrings("%USERPROFILE%") & "\.workbuddy\binaries\python\versions\3.13.12\python.exe"
    If fso.FileExists(p) Then
        FindPython = Q(p)
        Exit Function
    End If
End Function


Function ProbeOk(cmd)
    Dim r
    On Error Resume Next
    r = sh.Run(cmd, 0, True)
    ProbeOk = (Err.Number = 0 And r = 0)
    Err.Clear
    On Error GoTo 0
End Function
