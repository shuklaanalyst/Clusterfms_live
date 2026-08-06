import os
import sys
project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.append(project_root)
sys.path.append(os.path.join(project_root, 'database'))

"""Inspect app.db to understand Default Tenant data for migration planning."""
import sqlite3
import os

# Resolves to database/app.db once moved to database/utils/
db_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'app.db')
print(f"DB Path: {db_path}")
print(f"Exists: {os.path.exists(db_path)}")
print(f"Size: {os.path.getsize(db_path)} bytes")
print()

conn = sqlite3.connect(db_path)
cur = conn.cursor()

# List all tables
cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
tables = [r[0] for r in cur.fetchall()]
print(f"=== TABLES ({len(tables)}) ===")
for t in tables:
    print(f"  {t}")
print()

# Show tenants
print("=== TENANTS ===")
cur.execute("SELECT id, name FROM tenants")
tenants = cur.fetchall()
for t in tenants:
    print(f"  ID={t[0]}, Name='{t[1]}'")
print()

# For each table, show row counts filtered by tenant
print("=== ROW COUNTS PER TABLE (Default Tenant) ===")
default_tenant_id = None
for t in tenants:
    if 'default' in t[1].lower():
        default_tenant_id = t[0]
        break

if default_tenant_id is None:
    print("WARNING: No 'Default Tenant' found! Showing all tenant names above.")
else:
    print(f"Default Tenant ID: {default_tenant_id}")
    print()
    for table in tables:
        try:
            # Check if table has tenant_id column
            cur.execute(f"PRAGMA table_info({table})")
            cols = [r[1] for r in cur.fetchall()]
            has_tenant_id = 'tenant_id' in cols
            
            if table == 'tenants':
                cur.execute(f"SELECT COUNT(*) FROM {table} WHERE id = ?", (default_tenant_id,))
            elif has_tenant_id:
                cur.execute(f"SELECT COUNT(*) FROM {table} WHERE tenant_id = ?", (default_tenant_id,))
            else:
                cur.execute(f"SELECT COUNT(*) FROM {table}")
                count = cur.fetchone()[0]
                print(f"  {table}: {count} rows (NO tenant_id column)")
                continue
            
            count = cur.fetchone()[0]
            # Also get total
            cur.execute(f"SELECT COUNT(*) FROM {table}")
            total = cur.fetchone()[0]
            print(f"  {table}: {count} rows (of {total} total) {'[has tenant_id]' if has_tenant_id else ''}")
        except Exception as e:
            print(f"  {table}: ERROR - {e}")

print()

# Check testdb connectivity
print("=== TESTDB CONNECTIVITY CHECK ===")
try:
    import pymysql
    from dotenv import load_dotenv
    # Manual .env load
    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env')
    if os.path.exists(env_path):
        with open(env_path, 'r') as f:
            for line in f:
                line = line.strip()
                if line and '=' in line and not line.startswith('#'):
                    k, v = line.split('=', 1)
                    os.environ.setdefault(k.strip(), v.strip())
    
    host = os.environ.get('DB_HOST')
    port = int(os.environ.get('DB_PORT', 3306))
    user = os.environ.get('DB_USER')
    passwd = os.environ.get('DB_PASS')
    db_name = os.environ.get('DB_NAME', 'testdb')
    
    print(f"  Host: {host}")
    print(f"  Port: {port}")
    print(f"  User: {user}")
    print(f"  DB: {db_name}")
    
    import certifi, ssl
    ssl_ctx = ssl.create_default_context(cafile=certifi.where())
    
    conn_mysql = pymysql.connect(
        host=host, port=port, user=user, password=passwd,
        database=db_name, ssl=ssl_ctx
    )
    cur_mysql = conn_mysql.cursor()
    cur_mysql.execute("SHOW TABLES")
    mysql_tables = [r[0] for r in cur_mysql.fetchall()]
    print(f"  Connected OK! Tables in testdb: {mysql_tables}")
    
    # Check if tenants table exists and show tenants
    if 'tenants' in mysql_tables:
        cur_mysql.execute("SELECT id, name FROM tenants")
        print(f"  Existing tenants in testdb: {cur_mysql.fetchall()}")
    
    cur_mysql.close()
    conn_mysql.close()
except Exception as e:
    print(f"  ERROR: {e}")

conn.close()
