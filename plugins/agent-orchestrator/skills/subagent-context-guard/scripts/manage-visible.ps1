param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('enable', 'disable', 'status', 'audit-worktrees')]
    [string]$Action,

    [Parameter(Mandatory = $true)]
    [string]$Project,

    [string]$BaseBranch,
    [string]$Config
)

$ErrorActionPreference = 'Stop'
$utf8 = [System.Text.UTF8Encoding]::new($false)
[Console]::InputEncoding = $utf8
[Console]::OutputEncoding = $utf8
$OutputEncoding = $utf8

$pluginRoot = $env:CLAUDE_PLUGIN_ROOT
if ([string]::IsNullOrWhiteSpace($pluginRoot)) {
    $pluginRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..\..'))
}
$manager = Join-Path $pluginRoot 'scripts\governance\runtime\manage.py'
if (-not (Test-Path -LiteralPath $manager -PathType Leaf)) {
    throw 'Context Guard manager not found'
}

$runtime = $null
$runtimePrefix = ''
foreach ($candidate in @(
    @{ Name = 'python'; Prefix = '' },
    @{ Name = 'py'; Prefix = '-3' }
)) {
    $resolved = Get-Command $candidate.Name -ErrorAction SilentlyContinue
    if ($null -eq $resolved) { continue }
    $probe = @()
    if ($candidate.Prefix) { $probe += $candidate.Prefix }
    $probe += @('-c', 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)')
    & $resolved.Source @probe 1>$null 2>$null
    if ($LASTEXITCODE -eq 0) {
        $runtime = $resolved.Source
        $runtimePrefix = $candidate.Prefix
        break
    }
}
if ($null -eq $runtime) {
    throw 'Python 3.10 or newer is required'
}

$arguments = @()
if ($runtimePrefix) { $arguments += $runtimePrefix }
$arguments += @($manager, $Action, '--project', $Project)
if ($BaseBranch) { $arguments += @('--base-branch', $BaseBranch) }
if ($Config) { $arguments += @('--config', $Config) }
& $runtime @arguments
exit $LASTEXITCODE
