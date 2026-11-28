param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('mail', 'dingtalk')]
    [string]$Channel
)

$ErrorActionPreference = 'Stop'

function Write-BootstrapStatus {
    param([string]$Code)
    try {
        $logDirectory = Join-Path ([Environment]::GetFolderPath('UserProfile')) '.claude\logs'
        New-Item -ItemType Directory -Force -Path $logDirectory | Out-Null
        $line = '{0} {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz'), $Code
        Add-Content -LiteralPath (Join-Path $logDirectory 'agent-orchestrator-notifications-bootstrap.log') -Value $line -Encoding UTF8
    }
    catch {
        # Notification hooks must never block Claude Code when logging is unavailable.
    }
}

try {
    $hookPath = Join-Path $PSScriptRoot "$Channel\runtime\hook.py"
    if (-not (Test-Path -LiteralPath $hookPath -PathType Leaf)) {
        throw 'HOOK_NOT_FOUND'
    }

    $runtime = $null
    $runtimePrefix = @()
    foreach ($candidate in @(
        @{ Name = 'py.exe'; Prefix = @('-3') },
        @{ Name = 'python.exe'; Prefix = @() }
    )) {
        $resolved = Get-Command $candidate.Name -ErrorAction SilentlyContinue
        if ($null -eq $resolved) {
            continue
        }
        & $resolved.Source @($candidate.Prefix) -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' 2>$null
        if ($LASTEXITCODE -eq 0) {
            $runtime = $resolved.Source
            $runtimePrefix = $candidate.Prefix
            break
        }
    }

    if ($null -eq $runtime) {
        throw 'PYTHON_310_NOT_FOUND'
    }

    & $runtime @runtimePrefix $hookPath 2>$null | Out-Null
    exit 0
}
catch {
    Write-BootstrapStatus 'HOOK_LAUNCH_FAILED'
    exit 0
}
