#Requires -RunAsAdministrator
<#
.SYNOPSIS
    Idempotent IIS 10 + Waitress + HTTPS setup script for DMSE Inventory on Windows Server 2016 Datacenter.
.DESCRIPTION
    Run from an elevated Windows PowerShell 5.1 prompt after completing:
      1. PostgreSQL 16 setup
      2. Python 3.12 virtual environment + pip install + migrate + collectstatic
      3. Copying pre-built app\dist\spa files
#>
[CmdletBinding()]
param(
    [string]$AppRoot = "C:\inetpub\dmse-inventory",
    [string]$SiteName = "DMSEInventory",
    [string]$AppPoolName = "DMSEInventoryPool",
    [int]$HttpPort = 80,
    [int]$HttpsPort = 443,
    [int]$WaitressPort = 8000,
    [string]$CertThumbprint = "",
    [string]$ServiceName = "DMSEInventoryWaitress",
    [string]$PgBinDir = "C:\Program Files\PostgreSQL\16\bin",
    [string]$BackupDir = "C:\Backups\DMSEInventory"
)

$ErrorActionPreference = "Stop"

Write-Host "=== DMSE Inventory IIS Setup (Windows Server 2016) ===" -ForegroundColor Cyan
Write-Host "AppRoot: $AppRoot"

if (-not (Test-Path "$AppRoot\manage.py")) {
    throw "manage.py not found under $AppRoot. Verify -AppRoot points to the DMSE Inventory project root."
}
$SpaRoot = Join-Path $AppRoot "app\dist\spa"
if (-not (Test-Path "$SpaRoot\index.html")) {
    throw "Pre-built SPA not found at $SpaRoot\index.html. Build the frontend first ('npm run build' in app/) and copy app\dist\spa."
}

$StaticRoot = Join-Path $AppRoot "static_new"
$MediaRoot  = Join-Path $AppRoot "media"
$LogsRoot   = Join-Path $AppRoot "logs"
New-Item -ItemType Directory -Force -Path $StaticRoot, $MediaRoot, $LogsRoot, $BackupDir | Out-Null

# 1. Enable required IIS features on Windows Server 2016
Write-Host "[1/8] Installing/verifying IIS Windows features..." -ForegroundColor Yellow
$features = @(
    "Web-Server",
    "Web-Common-Http",
    "Web-Static-Content",
    "Web-Default-Doc",
    "Web-Http-Errors",
    "Web-Filtering",
    "Web-Http-Logging",
    "Web-Stat-Compression",
    "Web-Dyn-Compression",
    "Web-Mgmt-Console"
)
Install-WindowsFeature -Name $features | Out-Null

# 2. Verify URL Rewrite 2.1 and ARR 3.0 are installed
Write-Host "[2/8] Checking URL Rewrite 2.1 and ARR 3.0 modules..." -ForegroundColor Yellow
$rewriteDll = Join-Path $env:SystemRoot "System32\inetsrv\rewrite.dll"
$arrDll     = Join-Path $env:ProgramFiles "IIS\Application Request Routing\requestRouter.dll"
if (-not (Test-Path $rewriteDll)) {
    throw "IIS URL Rewrite 2.1 is not installed. Install rewrite_amd64_en-US.msi first, then re-run this script."
}
if (-not (Test-Path $arrDll)) {
    throw "IIS Application Request Routing (ARR) 3.0 is not installed. Install requestRouter_amd64.msi first, then re-run this script."
}

Import-Module WebAdministration

# Enable ARR reverse proxy & allow forwarded headers
Set-WebConfigurationProperty -pspath "MACHINE/WEBROOT/APPHOST" -filter "system.webServer/proxy" -name "enabled" -value "True"
Set-WebConfigurationProperty -pspath "MACHINE/WEBROOT/APPHOST" -filter "system.webServer/proxy" -name "preserveHostHeader" -value "True"

$allowedVars = @("HTTP_X_FORWARDED_PROTO", "HTTP_X_FORWARDED_HOST")
foreach ($var in $allowedVars) {
    $existing = Get-WebConfigurationProperty -pspath "MACHINE/WEBROOT/APPHOST" -filter "system.webServer/rewrite/allowedServerVariables" -name "Collection" |
        Where-Object { $_.name -eq $var }
    if (-not $existing) {
        Add-WebConfigurationProperty -pspath "MACHINE/WEBROOT/APPHOST" -filter "system.webServer/rewrite/allowedServerVariables" -name "." -value @{ name = $var }
    }
}

# 3. Auto-detect hostname and active LAN IPv4 addresses
Write-Host "[3/8] Detecting server hostname & LAN IPv4 addresses..." -ForegroundColor Yellow
$hostName = $env:COMPUTERNAME
$fqdn = [System.Net.Dns]::GetHostEntry($hostName).HostName
$lanIps = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object {
        $_.IPAddress -notlike "127.*" -and
        $_.IPAddress -notlike "169.254.*" -and
        $_.PrefixOrigin -ne "WellKnown"
    } |
    Select-Object -ExpandProperty IPAddress -Unique

$sanEntries = New-Object System.Collections.Generic.List[string]
$sanEntries.Add("DNS=localhost")
$sanEntries.Add("DNS=$hostName")
if ($fqdn -and $fqdn -ne $hostName) { $sanEntries.Add("DNS=$fqdn") }
$sanEntries.Add("IPAddress=127.0.0.1")
foreach ($ip in $lanIps) { $sanEntries.Add("IPAddress=$ip") }

Write-Host "    Host: $hostName | FQDN: $fqdn | LAN IPv4: $($lanIps -join ', ')"

# Update .env if missing
$envFile = Join-Path $AppRoot ".env"
if (-not (Test-Path $envFile)) {
    Write-Host "    Creating default .env from template..." -ForegroundColor Yellow
    $template = Get-Content (Join-Path $AppRoot "deploy\iis\.env.ws2016.example") -Raw
    $rng = New-Object byte[] 48
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($rng)
    $secret = [Convert]::ToBase64String($rng).Replace("+", "a").Replace("/", "b").Replace("=", "")
    $primaryIp = if ($lanIps.Count -gt 0) { $lanIps[0] } else { "127.0.0.1" }
    $hostsList = (@("localhost", "127.0.0.1", $hostName, $fqdn) + $lanIps | Select-Object -Unique) -join ","
    $originsList = (@("localhost", "127.0.0.1", $hostName, $fqdn) + $lanIps | Select-Object -Unique | ForEach-Object { "https://$_" }) -join ","

    $template = $template -replace "REPLACE_WITH_LONG_RANDOM_SECRET_KEY", $secret
    $template = $template -replace "ALLOWED_HOSTS=.*", "ALLOWED_HOSTS=$hostsList"
    $template = $template -replace "CSRF_TRUSTED_ORIGINS=.*", "CSRF_TRUSTED_ORIGINS=$originsList"
    $template = $template -replace "CORS_ALLOWED_ORIGINS=.*", "CORS_ALLOWED_ORIGINS=$originsList"
    $template = $template -replace "PUBLIC_BASE_URL=.*", "PUBLIC_BASE_URL=https://$primaryIp"
    Set-Content -Path $envFile -Value $template -Encoding UTF8
    Write-Host "    IMPORTANT: Edit $envFile to set POSTGRES_PASSWORD before starting the service!" -ForegroundColor Magenta
}

# 4. Create or select TLS Certificate (multi-SAN for localhost + LAN IPs)
Write-Host "[4/8] Configuring TLS certificate..." -ForegroundColor Yellow
$cert = $null
if ($CertThumbprint) {
    $cert = Get-ChildItem "Cert:\LocalMachine\My\$CertThumbprint" -ErrorAction SilentlyContinue
    if (-not $cert) { throw "Certificate with thumbprint $CertThumbprint not found in Cert:\LocalMachine\My." }
} else {
    $cert = Get-ChildItem "Cert:\LocalMachine\My" |
        Where-Object { $_.FriendlyName -eq "DMSE Inventory LAN TLS" } |
        Sort-Object NotAfter -Descending |
        Select-Object -First 1
    if (-not $cert -or $cert.NotAfter -lt (Get-Date).AddDays(30)) {
        $extText = "2.5.29.17={text}" + ($sanEntries -join "&")
        $cert = New-SelfSignedCertificate `
            -FriendlyName "DMSE Inventory LAN TLS" `
            -Subject "CN=$hostName" `
            -CertStoreLocation "Cert:\LocalMachine\My" `
            -KeyExportPolicy Exportable `
            -KeySpec KeyExchange `
            -HashAlgorithm SHA256 `
            -NotAfter (Get-Date).AddYears(5) `
            -TextExtension @($extText)
        $cerPath = Join-Path $AppRoot "deploy\iis\dmse-lan-cert.cer"
        Export-Certificate -Cert $cert -FilePath $cerPath -Force | Out-Null
        Write-Host "    Exported public cert to $cerPath (install on lab phones/PCs to trust HTTPS)." -ForegroundColor Green
    }
}

# 5. Copy web.config & set NTFS permissions
Write-Host "[5/8] Deploying web.config and NTFS permissions..." -ForegroundColor Yellow
Copy-Item (Join-Path $AppRoot "deploy\iis\web.config") (Join-Path $SpaRoot "web.config") -Force
icacls $SpaRoot    /grant "IIS_IUSRS:(OI)(CI)RX" /T /Q | Out-Null
icacls $StaticRoot /grant "IIS_IUSRS:(OI)(CI)RX" /T /Q | Out-Null
icacls $MediaRoot  /grant "IIS_IUSRS:(OI)(CI)M"  /T /Q | Out-Null

# 6. Configure IIS AppPool, Site & Virtual Directories
Write-Host "[6/8] Creating/updating IIS site '$SiteName'..." -ForegroundColor Yellow
if (-not (Test-Path "IIS:\AppPools\$AppPoolName")) {
    New-WebAppPool -Name $AppPoolName | Out-Null
}
Set-ItemProperty "IIS:\AppPools\$AppPoolName" -Name "managedRuntimeVersion" -Value ""

if (Get-Website -Name $SiteName -ErrorAction SilentlyContinue) {
    Remove-Website -Name $SiteName
}

# Stop Default Web Site if it occupies port 80
$defaultSite = Get-Website -Name "Default Web Site" -ErrorAction SilentlyContinue
if ($defaultSite -and $defaultSite.State -eq "Started") {
    Stop-Website -Name "Default Web Site"
    Write-Host "    Stopped 'Default Web Site' to free port $HttpPort." -ForegroundColor Gray
}

New-Website -Name $SiteName -PhysicalPath $SpaRoot -ApplicationPool $AppPoolName -Port $HttpPort | Out-Null
New-WebBinding -Name $SiteName -Protocol "https" -Port $HttpsPort -IPAddress "*" | Out-Null

$httpsBinding = Get-WebBinding -Name $SiteName -Protocol "https" -Port $HttpsPort
$httpsBinding.AddSslCertificate($cert.Thumbprint, "my")

New-WebVirtualDirectory -Site $SiteName -Name "static" -PhysicalPath $StaticRoot | Out-Null
New-WebVirtualDirectory -Site $SiteName -Name "media"  -PhysicalPath $MediaRoot  | Out-Null
Start-Website -Name $SiteName

# 7. Register Waitress WSGI backend service (NSSM preferred, Scheduled Task fallback)
Write-Host "[7/8] Registering Waitress backend service..." -ForegroundColor Yellow
$pythonExe = Join-Path $AppRoot ".venv\Scripts\python.exe"
$waitressScript = Join-Path $AppRoot "deploy\iis\run_waitress.py"
if (-not (Test-Path $pythonExe)) {
    Write-Warning "Python venv not found at $pythonExe. Create the venv and re-run step 7 to register the Waitress service."
} else {
    $nssm = Get-Command nssm -ErrorAction SilentlyContinue
    $nssmPath = if ($nssm) { $nssm.Source } elseif (Test-Path "C:\Tools\nssm\nssm.exe") { "C:\Tools\nssm\nssm.exe" } else { $null }
    if ($nssmPath) {
        & $nssmPath stop $ServiceName 2>$null | Out-Null
        & $nssmPath remove $ServiceName confirm 2>$null | Out-Null
        & $nssmPath install $ServiceName $pythonExe $waitressScript | Out-Null
        & $nssmPath set $ServiceName AppDirectory $AppRoot | Out-Null
        & $nssmPath set $ServiceName AppStdout (Join-Path $LogsRoot "waitress_stdout.log") | Out-Null
        & $nssmPath set $ServiceName AppStderr (Join-Path $LogsRoot "waitress_stderr.log") | Out-Null
        & $nssmPath set $ServiceName Start SERVICE_AUTO_START | Out-Null
        & $nssmPath start $ServiceName | Out-Null
        Write-Host "    Started Windows Service '$ServiceName' via NSSM." -ForegroundColor Green
    } else {
        $action = New-ScheduledTaskAction -Execute $pythonExe -Argument "`"$waitressScript`"" -WorkingDirectory $AppRoot
        $trigger = New-ScheduledTaskTrigger -AtStartup
        $principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
        $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit (New-TimeSpan -Seconds 0)
        Register-ScheduledTask -TaskName $ServiceName -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
        Start-ScheduledTask -TaskName $ServiceName
        Write-Host "    Registered & started Scheduled Task '$ServiceName' (NSSM not found; using SYSTEM startup task)." -ForegroundColor Green
    }
}

# 8. Windows Firewall + Daily Maintenance Tasks
Write-Host "[8/8] Configuring Firewall rules & daily scheduled tasks..." -ForegroundColor Yellow
if (-not (Get-NetFirewallRule -DisplayName "DMSE Inventory HTTP (80)" -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -DisplayName "DMSE Inventory HTTP (80)" -Direction Inbound -Protocol TCP -LocalPort $HttpPort -Profile Domain,Private -Action Allow | Out-Null
}
if (-not (Get-NetFirewallRule -DisplayName "DMSE Inventory HTTPS (443)" -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -DisplayName "DMSE Inventory HTTPS (443)" -Direction Inbound -Protocol TCP -LocalPort $HttpsPort -Profile Domain,Private -Action Allow | Out-Null
}

if (Test-Path $pythonExe) {
    $alertAction = New-ScheduledTaskAction -Execute $pythonExe -Argument "manage.py run_compliance_alerts" -WorkingDirectory $AppRoot
    $alertTrigger = New-ScheduledTaskTrigger -Daily -At "08:00AM"
    $alertPrincipal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
    Register-ScheduledTask -TaskName "DMSEInventory-ComplianceAlerts" -Action $alertAction -Trigger $alertTrigger -Principal $alertPrincipal -Force | Out-Null
}

$pgDump = Join-Path $PgBinDir "pg_dump.exe"
if (Test-Path $pgDump) {
    $backupCmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -Command `"& '$pgDump' -h 127.0.0.1 -U dmse_app -Fc -f '$BackupDir\dmse_`$(Get-Date -Format yyyyMMdd).dump' dmse_inventory`""
    $bakAction = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c $backupCmd"
    $bakTrigger = New-ScheduledTaskTrigger -Daily -At "02:00AM"
    $bakPrincipal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
    Register-ScheduledTask -TaskName "DMSEInventory-PgBackup" -Action $bakAction -Trigger $bakTrigger -Principal $bakPrincipal -Force | Out-Null
    Write-Host "    Daily pg_dump task created (configure pgpass.conf for unattended backup auth)." -ForegroundColor Gray
}

Write-Host ""
Write-Host "=== Setup Complete ===" -ForegroundColor Green
Write-Host "Local URL: https://localhost"
if ($lanIps.Count -gt 0) {
    Write-Host "LAN URL:   https://$($lanIps[0])"
}
Write-Host "Public cert for phones/PCs: $AppRoot\deploy\iis\dmse-lan-cert.cer"
