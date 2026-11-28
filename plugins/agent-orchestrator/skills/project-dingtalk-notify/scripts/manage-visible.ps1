param(
    [Parameter(Mandatory)] [string] $PythonPath,
    [Parameter(Mandatory)] [string] $RuntimeDir,
    [Parameter(Mandatory)] [ValidateSet('status', 'set-default', 'prepare', 'test', 'activate', 'disable')] [string] $Command,
    [string] $Root,
    [string] $Label,
    [switch] $ConfirmedReceived,
    [switch] $Inline
)
$ErrorActionPreference = 'Stop'
$pythonFull = [IO.Path]::GetFullPath($PythonPath)
$runtimeFull = [IO.Path]::GetFullPath($RuntimeDir)
$manager = Join-Path $runtimeFull 'manage.py'
if (-not [IO.File]::Exists($pythonFull)) { throw 'Python executable not found' }
if (-not [IO.File]::Exists($manager)) { throw 'DingTalk manager not found' }

$managerArgs = [Collections.Generic.List[string]]::new()
$managerArgs.Add($manager)
$managerArgs.Add($Command)
if ($Root) {
    $managerArgs.Add('--root')
    $managerArgs.Add($Root)
}
if ($Label) {
    $managerArgs.Add('--label')
    $managerArgs.Add($Label)
}
if ($ConfirmedReceived) { $managerArgs.Add('--confirmed-received') }

if ($Inline) {
    & $pythonFull @managerArgs
    exit $LASTEXITCODE
}

$payload = @{
    python = $pythonFull
    manager = $manager
    command = $Command
    root = $Root
    label = $Label
    confirmed = [bool]$ConfirmedReceived
} | ConvertTo-Json -Compress
$payload64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($payload))
$script = '$o=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String("' + $payload64 + '")) | ConvertFrom-Json; $a=@($o.manager,$o.command); if($o.root){$a += @("--root",$o.root)}; if($o.label){$a += @("--label",$o.label)}; if($o.confirmed){$a += "--confirmed-received"}; & $o.python @a; $result=$LASTEXITCODE; Read-Host "按 Enter 关闭窗口"; exit $result'
$encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($script))
$shell = Get-Command 'pwsh.exe' -ErrorAction SilentlyContinue
if ($null -eq $shell) { $shell = Get-Command 'powershell.exe' -ErrorAction SilentlyContinue }
if ($null -eq $shell) { throw 'PowerShell executable not found' }
$process = Start-Process -FilePath $shell.Source -ArgumentList @('-NoProfile', '-EncodedCommand', $encoded) -WindowStyle Normal -Wait -PassThru
exit $process.ExitCode
