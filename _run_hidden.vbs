Set sh = CreateObject("Wscript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = dir
pyw = dir & "\venv\Scripts\pythonw.exe"
If Not fso.FileExists(pyw) Then
  pyw = dir & "\venv\Scripts\python.exe"
End If
args = Chr(34) & pyw & Chr(34)
For i = 0 To WScript.Arguments.Count - 1
  args = args & " " & Chr(34) & WScript.Arguments(i) & Chr(34)
Next
' 0 = hidden window; False = do not wait. F12 still works inside the bot.
sh.Run args, 0, False
