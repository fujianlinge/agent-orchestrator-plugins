param(
    [Parameter(Mandatory)] [string] $ProjectRoot,
    [Parameter(Mandatory)] [string] $ProjectLabel,
    [Parameter(Mandatory)] [string] $RuntimeDir,
    [Parameter(Mandatory)] [string] $PythonPath
)
$ErrorActionPreference = 'Stop'
$manager = Join-Path $RuntimeDir 'manage.py'
$manager = [System.IO.Path]::GetFullPath($manager)
$payload = @{ root = $ProjectRoot; label = $ProjectLabel; python = $PythonPath; manager = $manager } | ConvertTo-Json -Compress
$payload64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($payload))
$script = '$o=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String("' + $payload64 + '")) | ConvertFrom-Json; & $o.python $o.manager prepare --root $o.root --label $o.label; $result=$LASTEXITCODE; Read-Host "按 Enter 关闭窗口"; exit $result'
$encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($script))
$shell = Get-Command 'pwsh.exe' -ErrorAction SilentlyContinue
if ($null -eq $shell) { $shell = Get-Command 'powershell.exe' -ErrorAction SilentlyContinue }
if ($null -eq $shell) { throw 'PowerShell executable not found' }
$process = Start-Process -FilePath $shell.Source -ArgumentList @('-NoProfile', '-EncodedCommand', $encoded) -WindowStyle Normal -Wait -PassThru
if ($process.ExitCode -ne 0) { throw 'Prepare was not completed; project remains disabled' }
