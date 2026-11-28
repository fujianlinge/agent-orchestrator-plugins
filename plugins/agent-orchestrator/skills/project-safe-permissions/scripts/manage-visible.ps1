param(
    [ValidateSet('status', 'preview', 'enable', 'disable', 'restore-backup')]
    [string]$Action,

    [string]$Project,

    [string]$State,

    [switch]$Child
)

$ErrorActionPreference = 'Stop'
$utf8 = [System.Text.UTF8Encoding]::new($false)
[Console]::InputEncoding = $utf8
[Console]::OutputEncoding = $utf8
$OutputEncoding = $utf8

if ($Child) {
    if ([string]::IsNullOrWhiteSpace($env:AGENT_ORCHESTRATOR_PERMISSION_REQUEST)) {
        throw 'Visible permission request is missing'
    }
    $request = $env:AGENT_ORCHESTRATOR_PERMISSION_REQUEST | ConvertFrom-Json
    $Action = [string]$request.Action
    $Project = [string]$request.Project
    $State = [string]$request.State
    if ($Action -notin @('enable', 'restore-backup')) { throw 'Invalid visible permission action' }
} elseif ([string]::IsNullOrWhiteSpace($Action) -or [string]::IsNullOrWhiteSpace($Project)) {
    throw 'Action and Project are required'
} elseif ($Action -in @('enable', 'restore-backup')) {
    $request = @{ Action = $Action; Project = $Project; State = $State } | ConvertTo-Json -Compress
    $previousRequest = $env:AGENT_ORCHESTRATOR_PERMISSION_REQUEST
    $env:AGENT_ORCHESTRATOR_PERMISSION_REQUEST = $request
    try {
        $quotedScript = '"' + $PSCommandPath.Replace('"', '""') + '"'
        $process = Start-Process -FilePath 'powershell.exe' -ArgumentList @(
            '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $quotedScript, '-Child'
        ) -PassThru -Wait
        exit $process.ExitCode
    } finally {
        if ($null -eq $previousRequest) {
            Remove-Item Env:AGENT_ORCHESTRATOR_PERMISSION_REQUEST -ErrorAction SilentlyContinue
        } else {
            $env:AGENT_ORCHESTRATOR_PERMISSION_REQUEST = $previousRequest
        }
    }
}

$projectPath = (Get-Item -LiteralPath $Project -ErrorAction Stop).FullName
$pluginRoot = $env:CLAUDE_PLUGIN_ROOT
if ([string]::IsNullOrWhiteSpace($pluginRoot)) {
    $pluginRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..\..'))
}
$manager = Join-Path $pluginRoot 'scripts\permissions\runtime\manage.py'
if (-not (Test-Path -LiteralPath $manager -PathType Leaf)) {
    throw 'Safe permissions manager not found'
}

$runtime = $null
$runtimePrefix = @()
foreach ($candidate in @(
    @{ Name = 'python'; Prefix = @() },
    @{ Name = 'py'; Prefix = @('-3') }
)) {
    $resolved = Get-Command $candidate.Name -ErrorAction SilentlyContinue
    if ($null -eq $resolved) { continue }
    & $resolved.Source @($candidate.Prefix + @('-c', 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)')) 1>$null 2>$null
    if ($LASTEXITCODE -eq 0) {
        $runtime = $resolved.Source
        $runtimePrefix = $candidate.Prefix
        break
    }
}
if ($null -eq $runtime) { throw 'Python 3.10 or newer is required' }

function Invoke-Manager([string[]]$Extra) {
    $arguments = @($runtimePrefix + @('-B', $manager) + $Extra + @('--project', $projectPath))
    if ($State) { $arguments += @('--state', $State) }
    $lines = @(& $runtime @arguments 2>&1)
    return [pscustomobject]@{
        Code = $LASTEXITCODE
        Lines = $lines
        Text = ($lines -join "`n")
    }
}

if ($Action -eq 'enable') {
    $preview = Invoke-Manager @('preview')
    $preview.Lines | ForEach-Object { Write-Host ([string]$_) }
    if ($preview.Code -ne 0) { exit $preview.Code }
    $previewData = $preview.Text | ConvertFrom-Json
    $answer = Read-Host 'Confirm the preview and enable safe project permissions? Type YES to continue'
    if ($answer -cne 'YES') {
        Write-Host 'Cancelled. Project was not changed.'
        if ($Child) { Read-Host 'Press Enter to close' | Out-Null }
        exit 3
    }
    $enabled = Invoke-Manager @('enable', '--expected-hash', $previewData.settingsHash, '--confirm-remove-unsafe')
    $enabled.Lines | ForEach-Object { Write-Host ([string]$_) }
    if ($enabled.Code -eq 0) {
        Write-Host 'Save work, completely exit all Claude Code / VS Code Claude windows, then restart Claude Code.'
    }
    if ($Child) { Read-Host 'Press Enter to close' | Out-Null }
    exit $enabled.Code
}

if ($Action -eq 'restore-backup') {
    $answer = Read-Host 'Restore the complete pre-enable backup? Type RESTORE to continue'
    if ($answer -cne 'RESTORE') {
        Write-Host 'Cancelled. Project was not changed.'
        if ($Child) { Read-Host 'Press Enter to close' | Out-Null }
        exit 3
    }
    $restored = Invoke-Manager @('restore-backup', '--confirm-restore')
    $restored.Lines | ForEach-Object { Write-Host ([string]$_) }
    if ($Child) { Read-Host 'Press Enter to close' | Out-Null }
    exit $restored.Code
}

$result = Invoke-Manager @($Action)
$result.Lines | ForEach-Object { Write-Host ([string]$_) }
exit $result.Code
