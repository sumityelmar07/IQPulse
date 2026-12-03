"""
Applies the missing `reviewer_error_feedback` database migration to MySQL.
"""

import os
import pymysql

# Load database credentials from .env
env = {
    "DB_HOST": "127.0.0.1",
    "DB_USER": "root",
    "DB_PASSWORD": "",
    "DB_NAME": "atlascopco_drawing_db"
}

for env_path in ["backend/Atlashost/.env", "backend/.env", ".env"]:
    if os.path.exists(env_path):
        with open(env_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    env[k.strip()] = v.strip().strip("'\"")

MIGRATION_SQL = """
CREATE TABLE IF NOT EXISTS reviewer_error_feedback (
    id BIGINT NOT NULL AUTO_INCREMENT,
    revision_id BIGINT NOT NULL,
    comment_key CHAR(64) NOT NULL,
    comment_index INT NOT NULL,
    comment_text TEXT NOT NULL,
    classifier_prediction VARCHAR(50) NULL,
    ai_suggestion VARCHAR(50) NULL,
    final_code VARCHAR(50) NULL,
    review_decision VARCHAR(32) NOT NULL,
    prediction_method VARCHAR(64) NOT NULL,
    model_version VARCHAR(128) NULL,
    explanation TEXT NULL,
    reviewer_id BIGINT NULL,
    reviewed_at DATETIME NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uq_feedback_revision_comment (revision_id, comment_key),
    KEY idx_feedback_final_code (final_code),
    CONSTRAINT fk_feedback_revision
        FOREIGN KEY (revision_id) REFERENCES drawing_revisions(id) ON DELETE CASCADE,
    CONSTRAINT fk_feedback_reviewer
        FOREIGN KEY (reviewer_id) REFERENCES users(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
"""

def main():
    print(f"[*] Connecting to MySQL ({env['DB_HOST']}:3306, DB: {env['DB_NAME']})...")
    conn = pymysql.connect(
        host=env["DB_HOST"],
        user=env["DB_USER"],
        password=env["DB_PASSWORD"],
        database=env["DB_NAME"],
        charset="utf8mb4",
        autocommit=True
    )
    try:
        with conn.cursor() as cursor:
            print("[*] Applying 'reviewer_error_feedback' table migration...")
            cursor.execute(MIGRATION_SQL)
            print("[+] Migration executed successfully!")
            
            # Verify table exists
            cursor.execute("SHOW TABLES LIKE 'reviewer_error_feedback'")
            result = cursor.fetchone()
            if result:
                print(f"[SUCCESS] Table '{result[0]}' is now verified and active in the database!")
                print("[+] The 'Database migration required' popup will no longer appear.")
            else:
                print("[ERROR] Table was not created.")
    finally:
        conn.close()

if __name__ == "__main__":
    main()

