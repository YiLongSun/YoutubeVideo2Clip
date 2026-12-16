# 在桌面建立「YTV2C」捷徑, 指向專案內的 YTV2C.bat
# 用法: 在專案資料夾按右鍵 > 用 PowerShell 執行, 或: powershell -ExecutionPolicy Bypass -File create_shortcut.ps1
$projectDir = $PSScriptRoot
$desktop = [Environment]::GetFolderPath('Desktop')
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut((Join-Path $desktop 'YTV2C.lnk'))
$shortcut.TargetPath = Join-Path $projectDir 'YTV2C.bat'
$shortcut.WorkingDirectory = $projectDir
$shortcut.WindowStyle = 7  # 最小化執行, 只在安裝環境時短暫出現
$shortcut.IconLocation = "$env:SystemRoot\System32\imageres.dll,18"
$shortcut.Description = 'YouTube 影片標記剪輯 (ytv2c)'
$shortcut.Save()
Write-Host "已建立桌面捷徑: $(Join-Path $desktop 'YTV2C.lnk')"
