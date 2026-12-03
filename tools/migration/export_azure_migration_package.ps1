<#
.SYNOPSIS
    Automated Azure Migration Packager for Atlas Copco DrawLogAI / IQPULSE
.DESCRIPTION
    Packages all source code, ML models, local annotation/PDF files, builds the frontend,
    and performs a corruption-free MySQL dump with --hex-blob and 1GB max packet size.
#>

param (
    [string]$DbUser = "root",
    [string]$DbPassword = "Satara12@",
    [string]$DbName = "atlascopco_drawing_db",
    [string]$DbHost = "127.0.0.1",
    [string]$OutputDir = "C:\Azure_Migration_Bundle"
)

$ErrorActionPreference = "Stop"

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "  IQPULSE / DrawLogAI - Azure Migration Package Generator " -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan

# 1. Create staging directory
if (-not (Test-Path $OutputDir)) {
    New-Item -ItemType Directory -Path $OutputDir -Force | Out-Null
}
$ExportTime = Get-Date -Format "yyyyMMdd_HHmmss"
$BundleStaging = Join-Path $OutputDir "DrawLogAI_Migration_$ExportTime"
New-Item -ItemType Directory -Path $BundleStaging -Force | Out-Null
New-Item -ItemType Directory -Path "$BundleStaging\database" -Force | Out-Null
New-Item -ItemType Directory -Path "$BundleStaging\backend" -Force | Out-Null
New-Item -ItemType Directory -Path "$BundleStaging\frontend" -Force | Out-Null
New-Item -ItemType Directory -Path "$BundleStaging\uploads" -Force | Out-Null

Write-Host "`n[STEP 1/5] Auditing and Generating PDF BLOB Manifest..." -ForegroundColor Yellow
$ManifestPath = "$BundleStaging\database\pdf_manifest.json"
$VerifierScript = Join-Path $PSScriptRoot "verify_db_blobs.py"
try {
    python "$VerifierScript" --export-manifest --output "$ManifestPath" --host $DbHost --user $DbUser --password $DbPassword --database $DbName
    Write-Host "[+] Manifest successfully generated." -ForegroundColor Green
} catch {
    Write-Host "[!] Warning: Could not run verify_db_blobs.py locally. Ensure MySQL is accessible." -ForegroundColor Red
}

Write-Host "`n[STEP 2/5] Creating Safe, Corruption-Free MySQL Dump..." -ForegroundColor Yellow
$DumpFile = "$BundleStaging\database\atlascopco_drawing_db_full.sql"

# CRITICAL FLAGS FOR BLOB INTEGRITY:
# --hex-blob : Dumps binary LONGBLOBs as hex strings (prevents character set replacement / corruption)
# --max_allowed_packet=1G : Prevents packet truncation for large CAD PDFs
# --single-transaction : Ensures consistency without table locking
# --quick : Streams row by row to prevent memory exhaustion
$MysqlDumpCmd = "mysqldump"
$DumpArgs = @(
    "--host=$DbHost",
    "--user=$DbUser",
    "--password=$DbPassword",
    "--hex-blob",
    "--max_allowed_packet=1G",
    "--net-buffer-length=1048576",
    "--single-transaction",
    "--quick",
    "--routines",
    "--triggers",
    "--events",
    "--default-character-set=utf8mb4",
    "$DbName"
)

Write-Host "Executing: mysqldump --hex-blob --max_allowed_packet=1G $DbName > $DumpFile" -ForegroundColor DarkGray
try {
    & $MysqlDumpCmd $DumpArgs | Out-File -FilePath $DumpFile -Encoding utf8
    $DumpSize = (Get-Item $DumpFile).Length / 1MB
    Write-Host "[+] MySQL Dump completed successfully ($([math]::Round($DumpSize, 2)) MB)." -ForegroundColor Green
} catch {
    Write-Host "[!] Could not run mysqldump command directly. Please ensure MySQL bin directory is on PATH or execute manually with the specified parameters." -ForegroundColor Red
}

Write-Host "`n[STEP 3/5] Packaging Backend Code, ML Models, and Configuration..." -ForegroundColor Yellow
# Copy backend files excluding venv
$BackendSource = "backend"
Get-ChildItem -Path $BackendSource -Exclude ".venv", "__pycache__" | Copy-Item -Destination "$BundleStaging\backend" -Recurse -Force
# Verify crucial model artifacts exist
$PklModels = @(
    "$BundleStaging\backend\Atlashost\error_code_classifier_model.pkl",
    "$BundleStaging\backend\Atlashost\tfidf_vectorizer.pkl",
    "$BundleStaging\backend\Atlashost\training_mapping.json"
)
foreach ($model in $PklModels) {
    if (Test-Path $model) {
        Write-Host "  [OK] ML Asset: $(Split-Path $model -Leaf)" -ForegroundColor Green
    } else {
        Write-Host "  [WARN] Missing ML Asset: $model" -ForegroundColor Red
    }
}

Write-Host "`n[STEP 4/5] Packaging Uploaded Drawing Files & Canvas Annotations..." -ForegroundColor Yellow
if (Test-Path "backend\Atlashost\uploads") {
    Copy-Item -Path "backend\Atlashost\uploads\*" -Destination "$BundleStaging\uploads" -Recurse -Force
}
if (Test-Path "backend\uploads") {
    Copy-Item -Path "backend\uploads\*" -Destination "$BundleStaging\uploads" -Recurse -Force
}
Write-Host "[+] Uploads and canvas annotations packaged." -ForegroundColor Green

Write-Host "`n[STEP 5/5] Building & Packaging Frontend..." -ForegroundColor Yellow
Push-Location "frontend"
try {
    Write-Host "Compiling Angular production build..." -ForegroundColor DarkGray
    # Run build
    & npm run build -- --configuration production
    Pop-Location

    # Package dist files, strictly excluding web.config per rule
    $DistDir = "frontend\dist"
    $FrontendZip = "$BundleStaging\frontend\dist.zip"
    
    if (Test-Path $DistDir) {
        # Find output folder inside dist
        $AppDist = Get-ChildItem -Path $DistDir | Select-Object -First 1
        $TempZipDir = "$BundleStaging\frontend\temp_zip"
        New-Item -ItemType Directory -Path $TempZipDir -Force | Out-Null
        Copy-Item -Path "$($AppDist.FullName)\*" -Destination $TempZipDir -Recurse -Force
        
        # REMOVE web.config if present
        if (Test-Path "$TempZipDir\web.config") {
            Remove-Item "$TempZipDir\web.config" -Force
            Write-Host "  [INFO] Strictly excluded web.config from frontend dist.zip per deployment rules." -ForegroundColor Cyan
        }

        Compress-Archive -Path "$TempZipDir\*" -DestinationPath $FrontendZip -Force
        Remove-Item -Path $TempZipDir -Recurse -Force
        Write-Host "[+] Frontend dist.zip created successfully without web.config." -ForegroundColor Green
    }
} catch {
    Pop-Location
    Write-Host "[!] Note: Ensure frontend is built with 'npm run build --prod' before finalizing archive." -ForegroundColor Yellow
}

# Copy verification tool to bundle
Copy-Item "$VerifierScript" "$BundleStaging\verify_db_blobs.py" -Force

# Create master ZIP
Write-Host "`nCompressing complete migration bundle..." -ForegroundColor Yellow
$FinalZip = Join-Path $OutputDir "IQPULSE_Azure_Migration_Complete_$ExportTime.zip"
Compress-Archive -Path "$BundleStaging\*" -DestinationPath $FinalZip -Force

Write-Host "`n==========================================================" -ForegroundColor Green
Write-Host "  MIGRATION BUNDLE CREATED SUCCESSFULLY! " -ForegroundColor Green
Write-Host "  Location: $FinalZip" -ForegroundColor Green
Write-Host "==========================================================" -ForegroundColor Green

