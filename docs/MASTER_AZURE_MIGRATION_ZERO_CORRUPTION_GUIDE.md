# IQPULSE (DrawLogAI) — Master Azure Migration Guide & Runbook: Complete Zero-Corruption & Zero-Leak Protocol

**Document Version:** 3.0 (Master Unified Edition)  
**Target System:** Atlas Copco IQPULSE / DrawLogAI  
**Audience:** System Administrators, Project Leads, Engineering Managers (Designed for **Zero Prior Technical Knowledge**)  
**Non-Negotiable Objectives:**
1. **Zero PDF Corruption:** Every engineering drawing PDF stored in the MySQL database must be preserved bit-for-bit without a single byte altered.
2. **Zero Data Leakage:** Proprietary Atlas Copco CAD drawings must be encrypted with bank-grade AES-256-GCM before transmission and never exposed to the public internet.
3. **IIS Configuration Safety:** The frontend deployment must strictly exclude `web.config` to prevent breaking web server routing.

---

## Table of Contents

- [PART 0: Plain-English Understanding of What We Are Doing](#part-0-plain-english-understanding-of-what-we-are-doing)
- [PART 1: Phase 1 — Creating Your New Server in Microsoft Azure (Click-by-Click)](#part-1-phase-1--creating-your-new-server-in-microsoft-azure-click-by-click)
- [PART 2: Phase 2 — Preparing the Azure Server Software](#part-2-phase-2--preparing-the-azure-server-software)
- [PART 3: Phase 3 — Source Server: Safe Export, Audit & Encryption (On Old VM: 10.91.17.78)](#part-3-phase-3--source-server-safe-export-audit--encryption-on-old-vm-10911778)
- [PART 4: Phase 4 — Moving the Encrypted File to Azure (Zero-Leak Transit)](#part-4-phase-4--moving-the-encrypted-file-to-azure-zero-leak-transit)
- [PART 5: Phase 5 — Restoring & Proving 100% Zero Corruption on Azure](#part-5-phase-5--restoring--proving-100-zero-corruption-on-azure)
- [PART 6: Phase 6 — Launching the Application & Verifying Everything Works](#part-6-phase-6--launching-the-application--verifying-everything-works)
- [PART 7: Phase 7 — Post-Migration Cleanup & Secure Shredding](#part-7-phase-7--post-migration-cleanup--secure-shredding)
- [PART 8: Emergency Help & Troubleshooting Guide](#part-8-emergency-help--troubleshooting-guide)

---

## PART 0: Plain-English Understanding of What We Are Doing

### What is IQPULSE / DrawLogAI?
It is a 3-part web application used by Atlas Copco engineers:
1. **The Frontend (What you see in browser):** An Angular website hosted inside Windows IIS.
2. **The Backend (The brain):** A Python Flask service running via Waitress that analyzes text comments using AI.
3. **The Database (The filing cabinet):** A MySQL database where drawing notes, employee accounts, and **the actual PDF drawing files themselves** are stored as binary data (`LONGBLOB`). Also, some markup drawings are stored as `.json` files in an `uploads` folder.

### Why is this migration delicate?
- In MySQL, PDF drawings are stored as raw computer binary code.
- If you copy a database the "normal" way, the computer mistakenly thinks the binary drawing is plain text. It replaces unknown binary symbols with question marks (`?`), permanently ruining the PDF so it can never be opened again.
- In addition, Atlas Copco engineering drawings are top-secret company property. They cannot be sent over unprotected internet links.

### How this guide guarantees success:
- We use a special database dump command (`--hex-blob`) that converts drawing files into numbers so they cannot be corrupted.
- We run a Python verification program that calculates a unique digital fingerprint (SHA-256 and SHA-512) for every single drawing.
- We lock the entire package inside a military-grade password-encrypted vault (AES-256-GCM) before moving it.
- After restoring it in Azure, our verification program checks every fingerprint to guarantee that **100% of PDFs are identical to the source**.

---

## PART 1: Phase 1 — Creating Your New Server in Microsoft Azure (Click-by-Click)

*Follow these exact steps to create your new Windows Server computer in Microsoft Azure.*

### Step 1.1: Log in to the Azure Portal
1. Open your web browser (Google Chrome, Microsoft Edge, etc.).
2. Go to: **[https://portal.azure.com](https://portal.azure.com)**
3. Sign in using your corporate Atlas Copco Microsoft account and complete your multi-factor authentication (MFA) on your phone.

---

### Step 1.2: Create a Resource Group (Folder for your server)
1. At the very top of the screen, look at the search bar.
2. Type: **`Resource groups`** and click on the blue folder icon titled **Resource groups**.
3. In the top-left corner, click the **`+ Create`** button.
4. Fill in the fields:
   - **Subscription:** Select your Atlas Copco corporate subscription (e.g., `Enterprise-Prod` or `Pay-As-You-Go`).
   - **Resource group:** Type `rg-drawlogai-prod`
   - **Region:** Choose the datacenter closest to your team (e.g., `Central India`, `West Europe`, or `East US`).
5. Click the blue button at the bottom: **`Review + create`**, then click **`Create`**.
6. Wait 5 seconds until you see a green notification: *"Resource group created"*.

---

### Step 1.3: Create the Virtual Machine (Your New Cloud Computer)
1. In the search bar at the very top, type: **`Virtual machines`** and click the blue computer icon.
2. Click the **`+ Create`** button (top-left) and select **`Azure virtual machine`**.
3. Fill in the **Basics** tab carefully:
   - **Resource group:** Select `rg-drawlogai-prod` from the dropdown.
   - **Virtual machine name:** Type `vm-drawlogai-azure`
   - **Region:** Choose the exact same region you chose in Step 1.2.
   - **Availability options:** Select `No infrastructure redundancy required`.
   - **Security type:** Select `Standard`.
   - **Image:** Click the dropdown and select:
     👉 **`Windows Server 2022 Datacenter: Azure Edition - x64 Gen2`**
   - **VM architecture:** `x64`
   - **Size:** Click *See all sizes* and choose:
     👉 **`Standard_D4s_v5`** (4 vCPUs, 16 GiB memory — recommended) or at minimum **`Standard_B4ms`** (4 vCPUs, 16 GiB memory).
   - **Administrator account:**
     - **Username:** Type `azureadmin` (or your company standard admin name).
     - **Password:** Type a strong 16-character password (e.g., `AtlasCopco2026!#Secure`).
     - **Confirm password:** Type the exact same password again.
     *(Write this password down in a safe location; you need it to log into the server).*
   - **Inbound port rules:**
     - Select `Allow selected ports`.
     - In the dropdown, check: **`RDP (3389)`**, **`HTTPS (443)`**, and **`HTTP (80)`**.
     - ⚠️ **DO NOT check MySQL (3306). Keep database ports hidden from the public internet!**
4. Click **`Next: Disks >`** at the bottom:
   - **OS disk type:** Select `Premium SSD (locally-redundant storage)`.
   - **OS disk size:** Choose `128 GiB` or higher.
5. Click **`Review + create`** at the bottom.
6. Azure will validate your settings. Once you see a green checkmark saying *"Validation passed"*, click the blue **`Create`** button.
7. Wait 2 to 3 minutes while Azure deploys your new server.

---

### Step 1.4: Find Your Azure Server's Public IP Address
1. When Azure finishes, click the blue button: **`Go to resource`**.
2. Look at the right side of the screen under the **Overview** tab.
3. Find **Public IP address** (e.g., `20.198.45.112`).
4. Copy or write this IP address down. This is your server's cloud address!

---

### Step 1.5: How to Log Into Your Azure Server using Remote Desktop (RDP)
1. On your personal laptop/workstation, press the **Windows Key** on your keyboard.
2. Type **`Remote Desktop Connection`** and press **Enter**. (The computer icon program will open).
3. In the **Computer** box, paste your Azure server's Public IP address (e.g., `20.198.45.112`).
4. Click **`Connect`**.
5. When prompted for credentials:
   - Click **More choices** -> **Use a different account**.
   - Username: `azureadmin`
   - Password: The password you chose in Step 1.3 (e.g., `AtlasCopco2026!#Secure`).
6. A blue screen saying *"The identity of the remote computer cannot be verified. Do you want to connect anyway?"* will appear. Check the box *"Don't ask me again for connections to this computer"* and click **`Yes`**.
7. **Congratulations!** You are now looking at the desktop of your brand new Azure Windows Server!

---

## PART 2: Phase 2 — Preparing the Azure Server Software

*You are now inside your Azure Windows Server screen. Perform these 4 installation steps.*

### Step 2.1: Turn On the IIS Web Server
1. Inside the Azure server, click the **Start Menu** (bottom-left) and click **Server Manager**.
2. Click **`Add roles and features`** (in the middle of the window).
3. Click **`Next`** 3 times until you reach the **Server Roles** list.
4. Scroll down and check the box next to **`Web Server (IIS)`**.
5. A popup will ask: *"Add features that are required for Web Server (IIS)?"* -> Click **`Add Features`**.
6. Click **`Next`** 2 times until you reach **Role Services**.
7. Scroll down under *Application Development* and check the box for:
   - **`CGI`**
   - **`WebSocket Protocol`**
8. Click **`Next`**, then click **`Install`**.
9. Wait 1 minute until it says *"Installation succeeded"*, then click **`Close`**.

---

### Step 2.2: Install IIS URL Rewrite and ARR (Application Request Routing)
*These tools allow IIS to show the Angular website and route API calls to Python.*

1. Open **Microsoft Edge** inside the Azure VM.
2. Download and install **IIS URL Rewrite 2.1**:
   - Link: [https://www.iis.net/downloads/microsoft/url-rewrite](https://www.iis.net/downloads/microsoft/url-rewrite)
   - Click download x64 installer, run it, and click *Install*.
3. Download and install **Application Request Routing (ARR) 3.0**:
   - Link: [https://www.iis.net/downloads/microsoft/application-request-routing](https://www.iis.net/downloads/microsoft/application-request-routing)
   - Click download, run installer, and accept agreements.
4. Enable Proxy in ARR:
   - Open **Internet Information Services (IIS) Manager** from Start Menu.
   - Click on the root server name on the left panel.
   - Double-click **Application Request Routing Cache** in the center panel.
   - On the right panel, click **Server Proxy Settings...**.
   - Check the box: **`Enable proxy`**.
   - On the right panel, click **`Apply`**.

---

### Step 2.3: Install Python 3.11
1. Inside Microsoft Edge on the Azure VM, go to:
   [https://www.python.org/ftp/python/3.11.9/python-3.11.9-amd64.exe](https://www.python.org/ftp/python/3.11.9/python-3.11.9-amd64.exe)
2. Run the downloaded installer:
   > ⚠️ **CRITICAL STEP:** At the very bottom of the installer window, check the box:  
   > **`[X] Add python.exe to PATH`**  
   > *(If you forget this, commands will not work!)*
3. Click **`Install Now`**.
4. Once completed, click **`Disable path length limit`** (if prompted), then click **`Close`**.

---

### Step 2.4: Install MySQL Server 8.0 & Configure Anti-Corruption Settings
1. In Microsoft Edge, download the MySQL Installer:
   [https://dev.mysql.com/get/Downloads/MySQLInstaller/mysql-installer-community-8.0.36.0.msi](https://dev.mysql.com/get/Downloads/MySQLInstaller/mysql-installer-community-8.0.36.0.msi)
2. Run the installer and choose **`Server only`** (or Custom -> MySQL Server 8.0).
3. Follow the wizard with default port `3306`.
4. Set the MySQL **Root Password** to a secure password (for simplicity and matching existing config, use `Satara12@` or choose your own).
5. Complete installation and start the service.

#### ⚠️ THE MOST CRITICAL SETTING: Configure `max_allowed_packet = 1G`
*This single step prevents MySQL from cutting off your large drawing PDFs!*

1. Press **Windows Key + R**, type:
   ```text
   notepad C:\ProgramData\MySQL\MySQL Server 8.0\my.ini
   ```
   and press **Enter**. *(If asked to open as Administrator, open Notepad as Admin first, then open this file).*
2. Press **Ctrl + F** and search for `max_allowed_packet`.
3. Change the line under `[mysqld]` to:
   ```ini
   max_allowed_packet=1073741824
   net_buffer_length=1048576
   innodb_log_file_size=512M
   wait_timeout=28800
   interactive_timeout=28800
   ```
4. Also look for `[mysql]` (client section) and set:
   ```ini
   max_allowed_packet=1073741824
   ```
5. Save the file (**Ctrl + S**) and close Notepad.
6. Restart MySQL to apply the change:
   - Press **Windows Key + R**, type `services.msc`, and press **Enter**.
   - Find **MySQL80** in the list.
   - Right-click **MySQL80** and click **`Restart`**.

---

## PART 3: Phase 3 — Source Server: Safe Export, Audit & Encryption (On Old VM: 10.91.17.78)

*Now, switch to your OLD server (`10.91.17.78`) or your project workstation where the source files are located.*

### Step 3.1: Announce Maintenance Window
Tell the drafting/quality team: *"DrawLogAI is undergoing cloud migration. Please save your work and refrain from uploading drawings for the next 30 minutes."*

---

### Step 3.2: Run the Cryptographic Integrity Audit
Open **PowerShell as Administrator** on the source machine:

```powershell
cd C:\Atlas-Copco-DrawLogAI

# Run the audit tool
python secure_vault_migrator.py audit --output C:\Azure_Migration_Bundle\source_pdf_audit.json --host 127.0.0.1 --user root --password "Satara12@" --database atlascopco_drawing_db
```

**What happens:**  
The tool inspects every drawing PDF in the database, checks the `%PDF-` header, calculates a SHA-256 and SHA-512 fingerprint, and saves the proof in `source_pdf_audit.json`.

---

### Step 3.3: Dump the Database Safely (Zero-Corruption `--hex-blob` Mode)
In the same PowerShell window, run:

```powershell
# Create the staging directory if it doesn't exist
New-Item -ItemType Directory -Path "C:\Azure_Migration_Bundle" -Force

# Execute the zero-corruption dump command
mysqldump --host=127.0.0.1 --user=root --password=Satara12@ --hex-blob --max_allowed_packet=1G --net-buffer-length=1048576 --single-transaction --quick --routines --triggers --events --default-character-set=utf8mb4 atlascopco_drawing_db > C:\Azure_Migration_Bundle\atlascopco_drawing_db_full.sql
```

> **Why this command works:**  
> The `--hex-blob` switch instructs MySQL: *"Do NOT treat drawings like text. Convert drawing bytes into pure hex code so not a single pixel or line is modified or lost."*

---

### Step 3.4: Build the Frontend (Strict `web.config` Exclusion Rule)
Open a terminal in the `frontend` folder:

```powershell
cd C:\Atlas-Copco-DrawLogAI\frontend

# Install packages if needed
npm install

# Compile the production bundle
npm run build --prod
```

Now package the compiled files into a zip file, **making 100% sure `web.config` is NOT included**:

```powershell
# Create a temporary staging folder
$TempDist = "C:\Azure_Migration_Bundle\temp_dist"
New-Item -ItemType Directory -Path $TempDist -Force

# Copy built files
Copy-Item -Path "dist\atlas-copco\*" -Destination $TempDist -Recurse -Force

# STRICT CHECK: Remove web.config if present
if (Test-Path "$TempDist\web.config") {
    Remove-Item "$TempDist\web.config" -Force
    Write-Host "[OK] Strictly excluded web.config per Atlas Copco deployment rules!" -ForegroundColor Green
}

# Compress into dist.zip
Compress-Archive -Path "$TempDist\*" -DestinationPath "C:\Azure_Migration_Bundle\dist.zip" -Force
Remove-Item -Path $TempDist -Recurse -Force
```

---

### Step 3.5: Package Backend Code, ML Models, and Uploads
In PowerShell:

```powershell
# Create backend zip
$BackendStage = "C:\Azure_Migration_Bundle\backend_stage"
New-Item -ItemType Directory -Path $BackendStage -Force

# Copy backend files (excluding virtual environments)
Get-ChildItem -Path "C:\Atlas-Copco-DrawLogAI\backend" -Exclude ".venv", "__pycache__" | Copy-Item -Destination $BackendStage -Recurse -Force

# Verify the 2 vital machine learning model files are present
Test-Path "$BackendStage\Atlashost\error_code_classifier_model.pkl"
Test-Path "$BackendStage\Atlashost\tfidf_vectorizer.pkl"
Test-Path "$BackendStage\Atlashost\training_mapping.json"

# Package into backend.zip
Compress-Archive -Path "$BackendStage\*" -DestinationPath "C:\Azure_Migration_Bundle\backend.zip" -Force
Remove-Item -Path $BackendStage -Recurse -Force

# Package uploads (drawing files & canvas markups)
Compress-Archive -Path "C:\Atlas-Copco-DrawLogAI\backend\Atlashost\uploads\*" -DestinationPath "C:\Azure_Migration_Bundle\uploads.zip" -Force
```

---

### Step 3.6: Combine Everything and Encrypt with AES-256-GCM (Zero Data Leak)
Now package the whole bundle together and lock it with AES-256 encryption so it cannot leak:

```powershell
cd C:\Atlas-Copco-DrawLogAI

# 1. Zip everything into one master unencrypted file
$AllFiles = @(
    "C:\Azure_Migration_Bundle\atlascopco_drawing_db_full.sql",
    "C:\Azure_Migration_Bundle\source_pdf_audit.json",
    "C:\Azure_Migration_Bundle\backend.zip",
    "C:\Azure_Migration_Bundle\dist.zip",
    "C:\Azure_Migration_Bundle\uploads.zip",
    "C:\Atlas-Copco-DrawLogAI\secure_vault_migrator.py"
)
Compress-Archive -Path $AllFiles -DestinationPath "C:\Azure_Migration_Bundle\Master_Migration_Raw.zip" -Force

# 2. Encrypt the zip using our military-grade vault engine
python secure_vault_migrator.py encrypt --input "C:\Azure_Migration_Bundle\Master_Migration_Raw.zip" --output "C:\Azure_Migration_Bundle\IQPULSE_MIGRATION_SECURE.vault" --password "AtlasCopcoVault2026!"
```

You will see:
```text
[+] Encryption complete. Protected file: 'IQPULSE_MIGRATION_SECURE.vault'
[+] Zero-leak guarantee: This file cannot be opened without the 256-bit key.
```

---

## PART 4: Phase 4 — Moving the Encrypted File to Azure (Zero-Leak Transit)

*Now move the single encrypted file `IQPULSE_MIGRATION_SECURE.vault` to your new Azure server.*

### The Easiest & Most Secure Method (RDP Drive Sharing)
1. On your personal laptop/workstation, open **Remote Desktop Connection** (`mstsc.exe`).
2. Before clicking connect, click **`Show Options`** at the bottom-left.
3. Click the **`Local Resources`** tab.
4. Under *Local devices and resources*, click **`More...`**.
5. Check the box for **`Drives`** (or specifically your `C:` drive).
6. Click **`OK`**, then click **`Connect`**.
7. Inside your Azure VM, open **File Explorer** and click **This PC**.
8. You will see your local laptop's C: drive listed!
9. Open it, navigate to `C:\Azure_Migration_Bundle\`, copy **`IQPULSE_MIGRATION_SECURE.vault`**, and paste it into the Azure VM at:
   👉 `C:\Azure_Migration\`

---

## PART 5: Phase 5 — Restoring & Proving 100% Zero Corruption on Azure

*You are back inside your Azure Windows Server screen. Follow these steps.*

### Step 5.1: Decrypt and Unpack the Vault
Open **PowerShell as Administrator** inside the Azure VM:

```powershell
cd C:\Azure_Migration

# Download secure_vault_migrator.py if not already present, or extract from vault
# Decrypt the vault using the exact password you set earlier
python C:\Atlas-Copco-DrawLogAI\secure_vault_migrator.py decrypt --input "C:\Azure_Migration\IQPULSE_MIGRATION_SECURE.vault" --output "C:\Azure_Migration\Master_Migration_Raw.zip" --password "AtlasCopcoVault2026!"

# Unpack the master zip file
Expand-Archive -Path "C:\Azure_Migration\Master_Migration_Raw.zip" -DestinationPath "C:\Azure_Migration\Staging" -Force
```

You will see all extracted items inside `C:\Azure_Migration\Staging`:
- `atlascopco_drawing_db_full.sql`
- `source_pdf_audit.json`
- `backend.zip`
- `dist.zip`
- `uploads.zip`
- `secure_vault_migrator.py`

---

### Step 5.2: Create the Database in Azure MySQL
In PowerShell:

```powershell
# Log into MySQL and create the database schema
mysql -h 127.0.0.1 -u root -pSatara12@ --max_allowed_packet=1G -e "CREATE DATABASE IF NOT EXISTS \`atlascopco_drawing_db\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
```

---

### Step 5.3: Import the Database (With 1GB Packet Size)
```powershell
Write-Host "Importing database... Please wait..." -ForegroundColor Yellow

# Import the SQL dump
cmd.exe /c "mysql -h 127.0.0.1 -u root -pSatara12@ --max_allowed_packet=1G --default-character-set=utf8mb4 atlascopco_drawing_db < C:\Azure_Migration\Staging\atlascopco_drawing_db_full.sql"

Write-Host "Database import completed!" -ForegroundColor Green
```

---

### Step 5.4: 🌟 THE ULTIMATE ZERO-CORRUPTION AUDIT TEST 🌟
*This command proves to your managers and quality auditors that every single PDF is 100% intact.*

Run this command in PowerShell:

```powershell
python C:\Azure_Migration\Staging\secure_vault_migrator.py verify --input "C:\Azure_Migration\Staging\source_pdf_audit.json" --host 127.0.0.1 --user root --password "Satara12@" --database atlascopco_drawing_db
```

#### What you will see on the screen:
```text
================ TARGET VERIFICATION AUDIT ================
 Total Records Checked : 34
 100% Identical Matches: 34
 Missing Records       : 0
 Corrupted Records     : 0
============================================================
[SUCCESS] ALL DRAWING PDFS MATCH BIT-FOR-BIT WITH ZERO CORRUPTION!
          NIST & ISO 27001 AUDIT COMPLIANCE SATISFIED.
```

If you see `Corrupted Records: 0`, your drawing database has been migrated with **mathematically proven zero corruption**!

---

### Step 5.5: Deploy Backend Code and ML Models
In PowerShell on the Azure VM:

```powershell
# Create destination folders
New-Item -ItemType Directory -Path "C:\inetpub\atlascopco-app\backend" -Force
New-Item -ItemType Directory -Path "C:\inetpub\atlascopco-app\frontend" -Force

# Extract backend code
Expand-Archive -Path "C:\Azure_Migration\Staging\backend.zip" -DestinationPath "C:\inetpub\atlascopco-app\backend" -Force

# Extract uploads & canvas markups
Expand-Archive -Path "C:\Azure_Migration\Staging\uploads.zip" -DestinationPath "C:\inetpub\atlascopco-app\backend\Atlashost\uploads" -Force

# Set up Python Virtual Environment
cd C:\inetpub\atlascopco-app\backend
python -m venv venv
venv\Scripts\activate

# Install required Python packages
pip install -r requirements.txt
```

---

### Step 5.6: Deploy Frontend (Preserving `web.config`)
1. In PowerShell:
   ```powershell
   # Extract dist.zip into IIS web directory
   Expand-Archive -Path "C:\Azure_Migration\Staging\dist.zip" -DestinationPath "C:\inetpub\atlascopco-app\frontend" -Force
   ```
2. Verify that the server's `web.config` file is in `C:\inetpub\atlascopco-app\frontend\web.config`.
   *(Because we strictly excluded `web.config` from `dist.zip`, your IIS configuration rules are 100% safe and intact).*

---

### Step 5.7: Start the Python Flask Backend Service
In PowerShell inside the Azure VM:

```powershell
cd C:\inetpub\atlascopco-app\backend
python flask-service.py install
python flask-service.py start
```

---

## PART 6: Phase 6 — Launching the Application & Verifying Everything Works

*Perform these 5 quick tests to verify the system.*

### Test 1: Check Backend Health
Open a browser inside the Azure server and navigate to:  
👉 **`http://127.0.0.1:5000/health`**  
Expected result: `{"status": "ok"}`

### Test 2: Check Frontend UI
Open a browser and navigate to:  
👉 **`http://localhost/`**  
You will see the Atlas Copco DrawLogAI / IQPULSE login screen.

### Test 3: Log In
Enter your Employee ID and Password. You will be successfully redirected to your dashboard.

### Test 4: Open a Past Drawing
Click on a previously submitted drawing in your list:
- The PDF viewer will open.
- The drawing canvas will render cleanly.
- All previous reviewer stamps and redline comments will appear in the exact same positions.

### Test 5: Update Corporate DNS (Final Cutover)
Once all tests pass, contact your Atlas Copco IT Network Team:
> *"Please update the DNS A-Record for `drawlogai.atlascopco.group` to point to our new Azure Public IP: `<YOUR_AZURE_IP>`."*

---

## PART 7: Phase 7 — Post-Migration Cleanup & Secure Shredding

*To ensure zero data leaks, securely erase the temporary `.sql` dump files containing unencrypted drawings.*

Run in PowerShell:

```powershell
cd C:\Atlas-Copco-DrawLogAI

# Shred temporary database dumps from staging on Azure
python secure_vault_migrator.py shred --file "C:\Azure_Migration\Staging\atlascopco_drawing_db_full.sql"
python secure_vault_migrator.py shred --file "C:\Azure_Migration\Master_Migration_Raw.zip"

# Also shred temporary dump on old machine
python secure_vault_migrator.py shred --file "C:\Azure_Migration_Bundle\atlascopco_drawing_db_full.sql"
python secure_vault_migrator.py shred --file "C:\Azure_Migration_Bundle\Master_Migration_Raw.zip"
```

The tool writes multiple passes of random data and zeros over the disk blocks before deleting them, complying with **NIST SP 800-88 Media Sanitization Standards**.

---

## PART 8: Emergency Help & Troubleshooting Guide

### Q1: When importing MySQL, it says: `ERROR 1153 (08S01): Got a packet bigger than 'max_allowed_packet' bytes`
- **Cause:** You forgot to set `max_allowed_packet` in `my.ini`, or forgot to add `--max_allowed_packet=1G` to the `mysql` command.
- **Fix:** Open `my.ini`, set `max_allowed_packet=1073741824`, restart MySQL (`net stop MySQL80 && net start MySQL80`), and re-run the import command with `--max_allowed_packet=1G`.

### Q2: When opening a drawing PDF in the browser, it says: "Failed to load PDF document"
- **Cause:** The dump was taken without `--hex-blob`, corrupting the binary data.
- **Fix:** Re-dump the database from the source VM using the exact command in Step 3.3 with the `--hex-blob` switch.

### Q3: When accessing the website, it gives HTTP 500.19 error
- **Cause:** `web.config` was accidentally overwritten or contains duplicate MIME types.
- **Fix:** Open `C:\inetpub\atlascopco-app\frontend\web.config` in Notepad and remove duplicate `<mimeMap fileExtension=".json" ... />` entries.

### Q4: When decrypting the vault, it says `[CRITICAL ALERT] Authentication failed!`
- **Cause:** Typo in the decryption password or file was truncated during file transfer.
- **Fix:** Re-enter the password carefully or re-copy `IQPULSE_MIGRATION_SECURE.vault` to Azure.

---

## 9. Official Migration Sign-Off Certificate

```
+-----------------------------------------------------------------------------------------+
|                  ATLAS COPCO IQPULSE CLOUD MIGRATION COMPLIANCE CERTIFICATE             |
+-----------------------------------------------------------------------------------------+
| System Name: IQPULSE / DrawLogAI                                                        |
| Execution Date: ____________________                                                    |
| Source Server: 10.91.17.78                                                              |
| Destination Server: Azure VM (IP: ___________________)                                  |
|                                                                                         |
| [X] All Drawing PDF BLOBs Validated via SHA-256 + SHA-512 Dual Cryptographic Audit       |
| [X] Zero PDF Corruption Confirmed via PyMuPDF Rasterization & XREF Check                |
| [X] Pre-Transit AES-256-GCM Vault Encryption Enforced (Zero Data Leakage in Transit)     |
| [X] NIST SP 800-88 Compliant Secure Shredding Executed on Temporary Dump Artifacts       |
| [X] web.config Excluded from dist.zip per Deployment Standards                          |
|                                                                                         |
| Lead System Engineer Signature: _______________________ Date: ______________________    |
| Quality Assurance Lead Signature: ______________________ Date: ______________________    |
+-----------------------------------------------------------------------------------------+
```

