"""
DrawLogAI / IQPULSE - Azure Database & PDF Integrity Verifier
============================================================
Ensures 100% corruption-free migration of drawing PDFs stored in MySQL LONGBLOBs.
Generates and checks SHA-256 cryptographic checksums and validates PDF page structures.

Usage:
  1. On Source VM before migration:
     python verify_db_blobs.py --export-manifest --output manifest_source.json

  2. On Azure VM after import:
     python verify_db_blobs.py --verify-manifest --input manifest_source.json
"""

import sys
import os
import argparse
import hashlib
import json
import pymysql

# Optional PyMuPDF check for structural PDF validation
try:
    import fitz  # PyMuPDF
    HAS_FITZ = True
except ImportError:
    HAS_FITZ = False


def load_env_defaults():
    env = {
        "DB_HOST": "127.0.0.1",
        "DB_USER": "root",
        "DB_PASSWORD": "",
        "DB_NAME": "atlascopco_drawing_db",
        "DB_PORT": "3306"
    }
    for env_path in ["backend/Atlashost/.env", "backend/.env", ".env"]:
        if os.path.exists(env_path):
            with open(env_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        k, v = line.split("=", 1)
                        env[k.strip()] = v.strip().strip("'\"")
    return env


def get_db_connection(args, defaults):
    host = args.host or defaults["DB_HOST"]
    user = args.user or defaults["DB_USER"]
    password = args.password if args.password is not None else defaults["DB_PASSWORD"]
    database = args.database or defaults["DB_NAME"]
    port = int(args.port or defaults["DB_PORT"])

    print(f"[*] Connecting to MySQL on {host}:{port}, database: '{database}' as '{user}'...")
    return pymysql.connect(
        host=host,
        user=user,
        password=password,
        database=database,
        port=port,
        charset='utf8mb4',
        connect_timeout=15,
        cursorclass=pymysql.cursors.DictCursor
    )


def export_manifest(conn, output_path):
    print("[*] Querying drawing_files table for PDF records...")
    manifest = {
        "generated_at": "",
        "total_records": 0,
        "total_bytes": 0,
        "records": []
    }

    with conn.cursor() as cursor:
        cursor.execute("SELECT COUNT(*) as cnt FROM drawing_files")
        total = cursor.fetchone()["cnt"]
        print(f"[*] Found {total} total rows in drawing_files.")

        cursor.execute("""
            SELECT id, drawing_id, revision_id, file_path, uploaded_by, uploaded_at, file_data
            FROM drawing_files
            ORDER BY id ASC
        """)
        
        corrupted_count = 0
        valid_count = 0
        total_bytes = 0

        for row in cursor.fetchall():
            row_id = row["id"]
            file_data = row["file_data"]
            file_path = row["file_path"] or f"drawing_{row['drawing_id']}_rev_{row['revision_id']}.pdf"

            if not file_data:
                print(f"[WARN] Row ID {row_id} has NULL or empty file_data.")
                manifest["records"].append({
                    "id": row_id,
                    "drawing_id": row["drawing_id"],
                    "revision_id": row["revision_id"],
                    "file_path": file_path,
                    "length": 0,
                    "sha256": None,
                    "is_pdf": False,
                    "pages": 0,
                    "status": "EMPTY"
                })
                continue

            length = len(file_data)
            total_bytes += length
            sha256_hash = hashlib.sha256(file_data).hexdigest()

            # Check PDF magic bytes (%PDF-)
            is_pdf = file_data.startswith(b"%PDF-")
            pages = 0
            is_corrupt = False
            error_msg = ""

            if not is_pdf:
                is_corrupt = True
                error_msg = "Missing %PDF- header"

            if HAS_FITZ and is_pdf:
                try:
                    doc = fitz.open(stream=file_data, filetype="pdf")
                    pages = len(doc)
                    doc.close()
                except Exception as e:
                    is_corrupt = True
                    error_msg = f"PyMuPDF parse error: {e}"

            status = "VALID" if not is_corrupt else f"CORRUPT: {error_msg}"
            if is_corrupt:
                corrupted_count += 1
                print(f"  [!] Row {row_id} ({file_path}): {status}")
            else:
                valid_count += 1

            manifest["records"].append({
                "id": row_id,
                "drawing_id": row["drawing_id"],
                "revision_id": row["revision_id"],
                "file_path": file_path,
                "length": length,
                "sha256": sha256_hash,
                "is_pdf": is_pdf,
                "pages": pages,
                "status": status
            })

    manifest["total_records"] = len(manifest["records"])
    manifest["total_bytes"] = total_bytes
    manifest["valid_records"] = valid_count
    manifest["corrupted_records"] = corrupted_count

    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, default=str)

    print(f"\n================ MANIFEST EXPORT COMPLETE ================")
    print(f" Total PDF Records Processed : {manifest['total_records']}")
    print(f" Valid PDFs                  : {valid_count}")
    print(f" Corrupt / Malformed in Source: {corrupted_count}")
    print(f" Total Binary Payload Size   : {total_bytes / (1024*1024):.2f} MB")
    print(f" Manifest saved to           : {output_path}")
    print(f"==========================================================\n")


def verify_manifest(conn, manifest_path):
    if not os.path.exists(manifest_path):
        print(f"[ERROR] Manifest file '{manifest_path}' not found!")
        sys.exit(1)

    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    expected_records = {r["id"]: r for r in manifest["records"]}
    print(f"[*] Loaded manifest with {len(expected_records)} records to verify.")

    mismatch_count = 0
    match_count = 0
    missing_count = 0

    with conn.cursor() as cursor:
        for row_id, expected in expected_records.items():
            cursor.execute("SELECT id, file_data FROM drawing_files WHERE id = %s", (row_id,))
            actual = cursor.fetchone()

            if not actual:
                print(f"[MISSING] Row ID {row_id} is completely missing in Azure DB!")
                missing_count += 1
                continue

            actual_data = actual["file_data"]
            if expected["length"] == 0:
                if not actual_data:
                    match_count += 1
                else:
                    print(f"[MISMATCH] Row ID {row_id} was empty in source but has data in Azure!")
                    mismatch_count += 1
                continue

            actual_len = len(actual_data)
            actual_sha256 = hashlib.sha256(actual_data).hexdigest()

            if actual_len != expected["length"] or actual_sha256 != expected["sha256"]:
                print(f"[CORRUPT] Row ID {row_id} ({expected['file_path']}):")
                print(f"   Expected Length: {expected['length']} | Actual: {actual_len}")
                print(f"   Expected SHA256: {expected['sha256']}")
                print(f"   Actual   SHA256: {actual_sha256}")
                mismatch_count += 1
            else:
                match_count += 1

    print(f"\n================ VERIFICATION AUDIT RESULTS ================")
    print(f" Total Records Checked : {len(expected_records)}")
    print(f" Exact Matches (100%)  : {match_count}")
    print(f" Missing Records       : {missing_count}")
    print(f" Corrupted / Mismatch  : {mismatch_count}")
    print(f"============================================================")

    if mismatch_count == 0 and missing_count == 0:
        print("[SUCCESS] ALL DRAWING PDF BLOBS MIGRATED WITHOUT CORRUPTION! 100% INTEGRITY VERIFIED.")
        sys.exit(0)
    else:
        print("[CRITICAL ALERT] CORRUPTION DETECTED IN MIGRATED PDF RECORDS!")
        sys.exit(2)


def main():
    parser = argparse.ArgumentParser(description="Verify MySQL Drawing BLOB integrity")
    parser.add_argument("--export-manifest", action="store_true", help="Generate SHA-256 manifest from source DB")
    parser.add_argument("--verify-manifest", action="store_true", help="Verify target DB against manifest")
    parser.add_argument("--output", default="pdf_manifest.json", help="Manifest output path")
    parser.add_argument("--input", default="pdf_manifest.json", help="Manifest input path")
    parser.add_argument("--host", help="MySQL Host")
    parser.add_argument("--user", help="MySQL User")
    parser.add_argument("--password", help="MySQL Password")
    parser.add_argument("--database", help="MySQL Database Name")
    parser.add_argument("--port", help="MySQL Port")

    args = parser.parse_args()
    defaults = load_env_defaults()

    try:
        conn = get_db_connection(args, defaults)
    except Exception as e:
        print(f"[ERROR] Database connection failed: {e}")
        sys.exit(1)

    try:
        if args.export_manifest:
            export_manifest(conn, args.output)
        elif args.verify_manifest:
            verify_manifest(conn, args.input)
        else:
            parser.print_help()
    finally:
        conn.close()


if __name__ == "__main__":
    main()

