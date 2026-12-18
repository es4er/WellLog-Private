param(
    [switch]$Restart
)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$jarPath = Join-Path $projectRoot 'target/app.jar'

if (-not (Test-Path -LiteralPath $jarPath)) {
    throw 'Backend jar not found. Build the project with .\mvnw.cmd package first.'
}
$listeners = @(Get-NetTCPConnection -State Listen -LocalPort 8088 -ErrorAction SilentlyContinue)
if ($listeners.Count -gt 0) {
    if (-not $Restart) {
        throw 'Port 8088 is already in use. Use -Restart to switch the known background backend into this terminal.'
    }
    $pidPath = Join-Path $projectRoot 'target/local-run/live-logging.pid'
    $knownBackendId = if (Test-Path -LiteralPath $pidPath) { [int](Get-Content -LiteralPath $pidPath -Raw).Trim() } else { 0 }
    $ownerIds = @($listeners.OwningProcess | Select-Object -Unique)
    if ($ownerIds.Count -ne 1 -or $ownerIds[0] -ne $knownBackendId -or $knownBackendId -le 0) {
        throw 'Another process owns port 8088. Stop that backend in its terminal with Ctrl+C first.'
    }
    $knownBackend = Get-CimInstance Win32_Process -Filter "ProcessId = $knownBackendId"
    if ($knownBackend.Name -ne 'java.exe' -or $knownBackend.CommandLine -notmatch '-jar\s+target[\\/]app\.jar') {
        throw 'The recorded process is not the expected WMS backend; it has been left running.'
    }
    Write-Host "Stopping the previous background WMS backend (PID=$knownBackendId)..." -ForegroundColor DarkGray
    Stop-Process -Id $knownBackendId
    Wait-Process -Id $knownBackendId -Timeout 20 -ErrorAction SilentlyContinue
    Set-Content -LiteralPath $pidPath -Value '0'
}

# Load local credentials without printing them or committing them into task configuration.
foreach ($environmentFile in @('infra/.env', '.env')) {
    $environmentPath = Join-Path $projectRoot $environmentFile
    if (-not (Test-Path -LiteralPath $environmentPath)) { continue }
    foreach ($line in Get-Content -LiteralPath $environmentPath -Encoding UTF8) {
        if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$') {
            $variableName = $Matches[1]
            $variableValue = $Matches[2].Trim()
            if ($variableValue.Length -ge 2 -and (
                ($variableValue.StartsWith('"') -and $variableValue.EndsWith('"')) -or
                ($variableValue.StartsWith("'") -and $variableValue.EndsWith("'")))) {
                $variableValue = $variableValue.Substring(1, $variableValue.Length - 2)
            }
            [Environment]::SetEnvironmentVariable($variableName, $variableValue, 'Process')
        }
    }
}

$javaExecutable = if ($env:JAVA_HOME -and (Test-Path (Join-Path $env:JAVA_HOME 'bin/java.exe'))) {
    Join-Path $env:JAVA_HOME 'bin/java.exe'
} else {
    $localJava = 'C:\Program Files\Java\jdk-17\bin\java.exe'
    if (Test-Path -LiteralPath $localJava) { $localJava }
    else { (Get-Command java -ErrorAction Stop).Source }
}
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$OutputEncoding = [Console]::OutputEncoding

Write-Host 'Starting WMS backend in this terminal. Request and cache events appear here immediately.' -ForegroundColor Cyan
Write-Host 'Press Ctrl+C to stop the backend.' -ForegroundColor DarkGray
Push-Location -LiteralPath $projectRoot
try {
    & $javaExecutable '-Dfile.encoding=UTF-8' -jar $jarPath
} finally {
    Pop-Location
}
