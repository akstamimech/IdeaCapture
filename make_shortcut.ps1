$startup = [Environment]::GetFolderPath('Startup')
$shell = New-Object -ComObject WScript.Shell
$link = $shell.CreateShortcut((Join-Path $startup 'Idea Capture.lnk'))
$link.TargetPath = Join-Path $PSScriptRoot '.venv\Scripts\pythonw.exe'
$link.Arguments = '"' + (Join-Path $PSScriptRoot 'idea_capture.py') + '"'
$link.WorkingDirectory = $PSScriptRoot
$link.Description = 'Idea Capture: Ctrl+Alt+I to capture a thought'
$link.Save()
Write-Host "Startup shortcut created in $startup"
