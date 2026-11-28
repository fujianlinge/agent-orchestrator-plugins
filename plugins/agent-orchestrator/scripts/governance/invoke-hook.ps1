$ErrorActionPreference = 'Stop'

function New-HiddenProcessStartInfo {
    param(
        [Parameter(Mandatory = $true)][string]$Executable,
        [Parameter(Mandatory = $true)][string[]]$Arguments,
        [bool]$RedirectStreams = $true
    )

    $quotedArguments = ($Arguments | ForEach-Object { '"' + ([string]$_).Replace('"', '\"') + '"' }) -join ' '
    $info = [System.Diagnostics.ProcessStartInfo]::new()
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardInput = $RedirectStreams
    $info.RedirectStandardOutput = $RedirectStreams
    $info.RedirectStandardError = $RedirectStreams

    if ([IO.Path]::GetExtension($Executable) -in @('.cmd', '.bat')) {
        $info.FileName = if ($env:ComSpec) { $env:ComSpec } else { Join-Path ([Environment]::SystemDirectory) 'cmd.exe' }
        $info.Arguments = '/d /s /c ""{0}" {1}"' -f $Executable, $quotedArguments
    }
    else {
        $info.FileName = $Executable
        $info.Arguments = $quotedArguments
    }
    return $info
}

function Stop-ChildProcessTree {
    param([Parameter(Mandatory = $true)][System.Diagnostics.Process]$Process)

    try {
        $info = [System.Diagnostics.ProcessStartInfo]::new()
        $info.FileName = Join-Path ([Environment]::SystemDirectory) 'taskkill.exe'
        $info.Arguments = '/PID {0} /T /F' -f $Process.Id
        $info.UseShellExecute = $false
        $info.CreateNoWindow = $true
        $info.RedirectStandardOutput = $true
        $info.RedirectStandardError = $true
        $killer = [System.Diagnostics.Process]::Start($info)
        if (-not $killer.WaitForExit(1500)) { $killer.Kill() }
        $killer.Dispose()
    } catch { }
    try { if (-not $Process.HasExited) { $Process.Kill() } } catch { }
    try { [void]$Process.WaitForExit(500) } catch { }
}

function Find-PythonCommand {
    param([string]$Name)
    # Get-Command may invoke slow command-not-found/module discovery on 5.1.
    # Only executable files on PATH are eligible interpreter candidates.
    foreach ($directory in ($env:PATH -split ';')) {
        if ([string]::IsNullOrWhiteSpace($directory)) { continue }
        foreach ($extension in @('.exe', '.cmd', '.bat')) {
            $path = Join-Path $directory.Trim('"') ($Name + $extension)
            if (Test-Path -LiteralPath $path -PathType Leaf) {
                return [pscustomobject]@{ Source = $path; CommandType = 'Application' }
            }
        }
    }
    return $null
}

try {
    $utf8 = [System.Text.UTF8Encoding]::new($false)
    [Console]::InputEncoding = $utf8
    [Console]::OutputEncoding = $utf8
    $payload = [Console]::In.ReadToEnd()
    $deadline = [DateTime]::UtcNow.AddSeconds(10)

    $pluginRoot = $env:CLAUDE_PLUGIN_ROOT
    if ([string]::IsNullOrWhiteSpace($pluginRoot)) {
        $pluginRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
    }
    $hookPath = Join-Path $pluginRoot 'scripts\governance\runtime\hook.py'
    if (-not (Test-Path -LiteralPath $hookPath -PathType Leaf)) {
        throw 'GOVERNANCE_HOOK_NOT_FOUND'
    }
    $probePath = Join-Path $pluginRoot 'scripts\governance\runtime\python_probe.py'
    if (-not (Test-Path -LiteralPath $probePath -PathType Leaf)) {
        throw 'GOVERNANCE_PROBE_NOT_FOUND'
    }

    $runtime = $null
    $runtimePrefix = ''
    foreach ($candidate in @(
        @{ Name = 'python'; Prefix = '' },
        @{ Name = 'py'; Prefix = '-3' }
    )) {
        $resolved = Find-PythonCommand $candidate.Name
        if ($null -eq $resolved) {
            continue
        }
        if ($env:AGENT_ORCHESTRATOR_DEBUG) {
            [Console]::Error.WriteLine(("Probe candidate={0} source={1} type={2}" -f $candidate.Name, $resolved.Source, $resolved.CommandType))
        }
        $remainingSeconds = ($deadline - [DateTime]::UtcNow).TotalSeconds
        if ($remainingSeconds -le 0) { throw 'GOVERNANCE_HOOK_TIMEOUT' }
        $probeMilliseconds = [Math]::Max(250, [Math]::Min(2000, [Math]::Floor($remainingSeconds * 1000)))
        $probeArguments = @()
        if ($candidate.Prefix) { $probeArguments += $candidate.Prefix }
        $probeArguments += $probePath
        # ProcessStartInfo gives Windows PowerShell 5.1 a reliable ExitCode;
        # Start-Process leaves ExitCode blank for .cmd shims on that runtime.
        # Keep a timed-out shim from inheriting the launcher's stdout/stderr.
        # Otherwise a surviving cmd.exe descendant can hold Claude's capture
        # pipes open even after this PowerShell process has failed open.
        $startInfo = New-HiddenProcessStartInfo -Executable $resolved.Source -Arguments $probeArguments
        $probeProcess = [System.Diagnostics.Process]::Start($startInfo)
        $probeProcess.StandardInput.BaseStream.Close()
        $probeStdoutTask = $probeProcess.StandardOutput.BaseStream.CopyToAsync([IO.Stream]::Null)
        $probeStderrTask = $probeProcess.StandardError.BaseStream.CopyToAsync([IO.Stream]::Null)
        $probeExited = $probeProcess.WaitForExit($probeMilliseconds)
        if (-not $probeExited) {
            Stop-ChildProcessTree -Process $probeProcess
            try { [void]$probeStdoutTask.Wait(250) } catch { }
            try { [void]$probeStderrTask.Wait(250) } catch { }
            $probeProcess.Dispose()
            continue
        }
        [void]$probeProcess.WaitForExit()
        $probeExitCode = $probeProcess.ExitCode
        $probeProcess.Dispose()
        if ($probeExitCode -eq 0) {
            $runtime = $resolved.Source
            $runtimePrefix = $candidate.Prefix
            break
        }
        if ($env:AGENT_ORCHESTRATOR_DEBUG) {
            [Console]::Error.WriteLine(("Probe exit candidate={0} code={1}" -f $candidate.Name, $probeExitCode))
        }
    }
    if ($null -eq $runtime) {
        throw 'PYTHON_310_NOT_FOUND'
    }

    $profileRoot = if ($env:USERPROFILE) { $env:USERPROFILE } else { [Environment]::GetFolderPath('UserProfile') }
    $configPath = Join-Path $profileRoot '.claude\project-subagent-context-guard.json'
    $hookArguments = @()
    if ($runtimePrefix) { $hookArguments += $runtimePrefix }
    $hookArguments += @($hookPath, 'hook', '--config', $configPath)
    $hookStartInfo = New-HiddenProcessStartInfo -Executable $runtime -Arguments $hookArguments
    $hookProcess = [System.Diagnostics.Process]::Start($hookStartInfo)
    $hookStdout = [IO.MemoryStream]::new()
    $hookStderr = [IO.MemoryStream]::new()
    $hookStdoutTask = $hookProcess.StandardOutput.BaseStream.CopyToAsync($hookStdout)
    $hookStderrTask = $hookProcess.StandardError.BaseStream.CopyToAsync($hookStderr)
    $payloadBytes = $utf8.GetBytes($payload)
    $hookProcess.StandardInput.BaseStream.Write($payloadBytes, 0, $payloadBytes.Length)
    $hookProcess.StandardInput.BaseStream.Flush()
    $hookProcess.StandardInput.BaseStream.Close()

    $remainingMilliseconds = [Math]::Floor(($deadline - [DateTime]::UtcNow).TotalMilliseconds)
    if ($remainingMilliseconds -lt 1 -or -not $hookProcess.WaitForExit($remainingMilliseconds)) {
        Stop-ChildProcessTree -Process $hookProcess
        $hookProcess.Dispose()
        throw 'GOVERNANCE_HOOK_TIMEOUT'
    }
    [void]$hookProcess.WaitForExit()
    [void]$hookStdoutTask.Wait(1000)
    [void]$hookStderrTask.Wait(1000)
    $hookOutput = $utf8.GetString($hookStdout.ToArray())
    $hookProcess.Dispose()
    if (-not [string]::IsNullOrEmpty($hookOutput)) {
        [Console]::Out.Write($hookOutput.TrimEnd("`r", "`n"))
    }
    exit 0
}
catch {
    # Governance is advisory. Bootstrap/runtime failures must not block Claude Code.
    if ($env:AGENT_ORCHESTRATOR_DEBUG) {
        [Console]::Error.WriteLine($_.Exception.ToString())
    }
    exit 0
}
