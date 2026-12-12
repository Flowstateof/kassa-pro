# Kassa Pro gozetcisi: serveri ise salir, coken ve ya donan serveri ozu yeniden qaldirir.
# Istifade:  powershell -ExecutionPolicy Bypass -File watchdog.ps1 [-Port 8793]
param([int]$Port = 8793, [int]$CheckSeconds = 20, [int]$MaxFails = 3)

$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$dataDir = if ($env:KASSA_DATA) { $env:KASSA_DATA } else { Join-Path $here "data" }
New-Item -ItemType Directory -Force $dataDir | Out-Null
$log = Join-Path $dataDir "watchdog.log"
$env:KASSA_PORT = "$Port"
$env:PYTHONIOENCODING = "utf-8"

function Write-Log($msg) {
    $line = "{0}  {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $msg
    Add-Content -Path $log -Value $line -Encoding utf8
}

function Start-Kassa {
    $p = Start-Process -FilePath "python" -ArgumentList "server.py" -WorkingDirectory $here -WindowStyle Hidden -PassThru
    Write-Log "server ise salindi (pid $($p.Id))"
    return $p
}

function Test-Kassa {
    try {
        $r = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/api/auth/users" -UseBasicParsing -TimeoutSec 10
        return $r.StatusCode -eq 200
    } catch { return $false }
}

Write-Log "gozetci basladi (port $Port)"
$proc = Start-Kassa
Start-Sleep -Seconds 8
$fails = 0
while ($true) {
    if ($proc.HasExited) {
        Write-Log "server dayanib (cixis kodu $($proc.ExitCode)) - yeniden qaldirilir"
        $proc = Start-Kassa; $fails = 0; Start-Sleep -Seconds 8; continue
    }
    if (Test-Kassa) { $fails = 0 }
    else {
        $fails++
        if ($fails -ge $MaxFails) {
            Write-Log "server $MaxFails defe cavab vermedi - dayandirilib yeniden qaldirilir"
            try { Stop-Process -Id $proc.Id -Force -ErrorAction Stop } catch {}
            $proc = Start-Kassa; $fails = 0; Start-Sleep -Seconds 8; continue
        }
    }
    Start-Sleep -Seconds $CheckSeconds
}
