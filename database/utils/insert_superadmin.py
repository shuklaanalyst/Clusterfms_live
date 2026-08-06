import os
import sys
project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.append(project_root)
sys.path.append(os.path.join(project_root, 'database'))

"""Read Super Admin from instance/app.db (SQLite) and insert into testdb (MySQL)."""
import os, sys, sqlite3
sys.path.append(os.getcwd())

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SQLITE_PATH = os.path.join(SCRIPT_DIR, "instance", "app.db")

# Load .env
env_path = os.path.join(SCRIPT_DIR, '.env')
if os.path.exists(env_path):
    with open(env_path, 'r') as f:
        for line in f:
            line = line.strip()
            if line and '=' in line and not line.startswith('#'):
                k, v = line.split('=', 1)
                os.environ.setdefault(k.strip(), v.strip())

# --- Step 1: Read Super Admin from SQLite ---
print(f"Reading from: {SQLITE_PATH}")
conn = sqlite3.connect(SQLITE_PATH)
conn.row_factory = sqlite3.Row
cur = conn.cursor()

cur.execute("SELECT * FROM users WHERE role = 'Super Admin'")
rows = cur.fetchall()

if not rows:
    print("No Super Admin found in instance/app.db!")
    conn.close()
    sys.exit(1)

print(f"Found {len(rows)} Super Admin user(s):\n")
for r in rows:
    print(f"  ID={r['id']}, username='{r['username']}', email='{r['email']}', tenant_id={r['tenant_id']}")

# --- Step 2: Insert into testdb ---
import pymysql, certifi, ssl as ssl_mod

ssl_ctx = ssl_mod.create_default_context(cafile=certifi.where())
mysql_conn = pymysql.connect(
    host=os.environ.get('DB_HOST'),
    port=int(os.environ.get('DB_PORT', 3306)),
    user=os.environ.get('DB_USER'),
    password=os.environ.get('DB_PASS'),
    database=os.environ.get('DB_NAME', 'testdb'),
    ssl=ssl_ctx, charset='utf8mb4', autocommit=False
)
mysql_cur = mysql_conn.cursor()

# Get MySQL columns
mysql_cur.execute("SHOW COLUMNS FROM users")
mysql_cols = [r[0] for r in mysql_cur.fetchall()]

sqlite_cols = [desc[0] for desc in cur.description]
common_cols = [c for c in sqlite_cols if c in mysql_cols]

inserted = 0
skipped = 0

for row in rows:
    d = dict(row)
    # Check duplicate by username
    mysql_cur.execute("SELECT id FROM users WHERE username = %s", (d['username'],))
    if mysql_cur.fetchone():
        print(f"  SKIP: '{d['username']}' already exists in testdb")
        skipped += 1
        continue

    col_names = ", ".join([f"`{c}`" for c in common_cols])
    placeholders = ", ".join(["%s"] * len(common_cols))
    values = [d.get(c) for c in common_cols]

    mysql_cur.execute(f"INSERT INTO users ({col_names}) VALUES ({placeholders})", values)
    inserted += 1
    print(f"  INSERTED: '{d['username']}'")

mysql_conn.commit()
mysql_cur.close()
mysql_conn.close()
conn.close()

print(f"\nDone! Inserted: {inserted}, Skipped: {skipped}")
