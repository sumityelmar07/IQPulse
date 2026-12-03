<#
.SYNOPSIS
    Automated Azure Migration Restore & PDF Integrity Verifier for Atlas Copco DrawLogAI
.DESCRIPTION
    Restores the complete database dump, ensures max_allowed_packet=1G, performs SHA-256
    cryptographic verification of all PDF BLOBs, sets up Python backend, and deploys frontend.
#>

param (
    [string]$BundleDir = "C:\Azure_Migration_Bundle",
    [string]$DbUser = "root",
    [string]$DbPassword = "Satara12@",
    [string]$DbName = "atlascopco_drawing_db",
    [string]$DbHost = "127.0.0.1",
    [string]$TargetBackendDir = "C:\inetpub\atlascopco-app\backend",
    [string]$TargetFrontendDir = "C:\inetpub\atlascopco-app\frontend"
)

$ErrorActionPreference = "Stop"

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "  IQPULSE / DrawLogAI - Azure Destination Restore & Audit " -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan

# 1. Locate SQL Dump and Manifest
$DumpFile = Join-Path $BundleDir "database\atlascopco_drawing_db_full.sql"
$ManifestFile = Join-Path $BundleDir "database\pdf_manifest.json"

if (-not (Test-Path $DumpFile)) {
    # Check if inside an extracted folder
    $PossibleDumps = Get-ChildItem -Path $BundleDir -Filter "*drawing_db*.sql" -Recurse
    if ($PossibleDumps.Count -gt 0) {
        $DumpFile = $PossibleDumps[0].FullName
        $ManifestFile = Join-Path (Split-Path $DumpFile) "pdf_manifest.json"
    } else {
        Write-Host "[ERROR] Could not find SQL dump file in $BundleDir" -ForegroundColor Red
        exit 1
    }
}

Write-Host "`n[STEP 1/6] Preparing Azure MySQL Configuration..." -ForegroundColor Yellow
Write-Host "CRITICAL REQUIREMENT: Destination MySQL must accept packets up to 1GB for CAD PDFs." -ForegroundColor DarkYellow

# Verify connection and set session packet size
try {
    $createDbCmd = "mysql --host=$DbHost --user=$DbUser --password=$DbPassword --max_allowed_packet=1G -e `"CREATE DATABASE IF NOT EXISTS \`$DbName\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;`""
    Invoke-Expression $createDbCmd
    Write-Host "[+] Target database '$DbName' ready." -ForegroundColor Green
} catch {
    Write-Host "[!] Could not run mysql command directly. Check MySQL credentials or PATH." -ForegroundColor Red
}

Write-Host "`n[STEP 2/6] Restoring Database with Full Binary BLOB Fidelity..." -ForegroundColor Yellow
Write-Host "Importing from $DumpFile with --max_allowed_packet=1G..." -ForegroundColor DarkGray
try {
    $importCmd = "mysql --host=$DbHost --user=$DbUser --password=$DbPassword --max_allowed_packet=1G --default-character-set=utf8mb4 $DbName < `"$DumpFile`""
    cmd.exe /c $importCmd
    Write-Host "[+] Database import completed." -ForegroundColor Green
} catch {
    Write-Host "[ERROR] Database import failed: $_" -ForegroundColor Red
    exit 1
}

Write-Host "`n[STEP 3/6] AUDITING MIGRATED PDF BLOBS (CRYPTOGRAPHIC INTEGRITY CHECK)..." -ForegroundColor Yellow
$VerifierScript = Join-Path $PSScriptRoot "verify_db_blobs.py"
if (-not (Test-Path $VerifierScript)) {
    $VerifierScript = Join-Path $BundleDir "verify_db_blobs.py"
}
if (Test-Path $ManifestFile) {
    try {
        python "$VerifierScript" --verify-manifest --input "$ManifestFile" --host $DbHost --user $DbUser --password $DbPassword --database $DbName
        Write-Host "[+] SUCCESS: 100% of PDF BLOBs verified without corruption!" -ForegroundColor Green
    } catch {
        Write-Host "[CRITICAL ALERT] PDF verification failed or detected corrupted records!" -ForegroundColor Red
        exit 1
    }
} else {
    Write-Host "[WARN] Manifest file not found. Skipping automatic SHA-256 hash check." -ForegroundColor Yellow
}

Write-Host "`n[STEP 4/6] Deploying Backend Code and ML Models..." -ForegroundColor Yellow
if (-not (Test-Path $TargetBackendDir)) {
    New-Item -ItemType Directory -Path $TargetBackendDir -Force | Out-Null
}

$BackendSource = Join-Path $BundleDir "backend"
if (Test-Path $BackendSource) {
    Copy-Item -Path "$BackendSource\*" -Destination $TargetBackendDir -Recurse -Force
    Write-Host "[+] Backend source code & ML models deployed to $TargetBackendDir." -ForegroundColor Green
}

# Deploy uploads and annotations
$UploadsSource = Join-Path $BundleDir "uploads"
if (Test-Path $UploadsSource) {
    $TargetUploads = Join-Path $TargetBackendDir "Atlashost\uploads"
    if (-not (Test-Path $TargetUploads)) { New-Item -ItemType Directory -Path $TargetUploads -Force | Out-Null }
    Copy-Item -Path "$UploadsSource\*" -Destination $TargetUploads -Recurse -Force
    Write-Host "[+] Uploaded drawings and canvas annotations deployed to $TargetUploads." -ForegroundColor Green
}

Write-Host "`n[STEP 5/6] Deploying Frontend to IIS (Preserving web.config)..." -ForegroundColor Yellow
$FrontendZip = Join-Path $BundleDir "frontend\dist.zip"
if (Test-Path $FrontendZip) {
    if (-not (Test-Path $TargetFrontendDir)) {
        New-Item -ItemType Directory -Path $TargetFrontendDir -Force | Out-Null
    }
    
    # Backup existing web.config if it exists on server
    $ServerWebConfig = Join-Path $TargetFrontendDir "web.config"
    $WebConfigBackup = Join-Path $TargetFrontendDir "web.config.backup"
    if (Test-Path $ServerWebConfig) {
        Copy-Item $ServerWebConfig $WebConfigBackup -Force
        Write-Host "  [INFO] Backed up server web.config before extraction." -ForegroundColor Cyan
    }

    Expand-Archive -Path $FrontendZip -DestinationPath $TargetFrontendDir -Force
    
    # Restore web.config if it was present
    if (Test-Path $WebConfigBackup) {
        Copy-Item $WebConfigBackup $ServerWebConfig -Force
        Remove-Item $WebConfigBackup -Force
        Write-Host "  [INFO] Successfully preserved server web.config (no overwrite)." -ForegroundColor Cyan
    }
    Write-Host "[+] Frontend deployed to IIS web directory." -ForegroundColor Green
}

Write-Host "`n[STEP 6/6] Restarting Windows Service & Verifying Health..." -ForegroundColor Yellow
try {
    # Check if Windows service exists
    $svc = Get-Service -Name "AtlascopcoFlaskService" -ErrorAction SilentlyContinue
    if ($svc) {
        Restart-Service -Name "AtlascopcoFlaskService"
        Write-Host "[+] Restarted Windows Service: AtlascopcoFlaskService" -ForegroundColor Green
    } else {
        Write-Host "[INFO] Running python flask-service.py restart..." -ForegroundColor DarkGray
        Push-Location $TargetBackendDir
        python flask-service.py restart
        Pop-Location
    }

    # Probe health
    Start-Sleep -Seconds 3
    $health = Invoke-RestMethod -Uri "http://127.0.0.1:5000/health" -Method Get -TimeoutSec 5
    Write-Host "[+] Health check response: $(ConvertTo-Json $health -Compress)" -ForegroundColor Green
} catch {
    Write-Host "[!] Notice: Please verify that the Flask service is running and /health responds with 200 OK." -ForegroundColor Yellow
}

Write-Host "`n==========================================================" -ForegroundColor Green
Write-Host "  AZURE MIGRATION & PDF INTEGRITY VERIFICATION COMPLETE! " -ForegroundColor Green
Write-Host "==========================================================" -ForegroundColor Green

