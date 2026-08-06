import os
import sys
project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.append(project_root)
sys.path.append(os.path.join(project_root, 'database'))

# Migration: Copy Default Tenant data from app.db (SQLite) → testdb (MySQL/TiDB)
#
# SAFETY:
#   - Only copies rows belonging to the "Default Tenant" (matched by name).
#   - Existing data in testdb for OTHER tenants is NOT touched.
#   - If Default Tenant already exists in testdb, it will be SKIPPED (no duplicates).
#   - Foreign key checks are disabled during insert, re-enabled after.
#   - Dry-run mode by default; set DRY_RUN = False to execute.
#
# USAGE:
#   python migrate_default_tenant.py          # dry-run (shows what would be copied)
#   python migrate_default_tenant.py --run    # actual migration

import sqlite3
import os
import sys
import json
from datetime import datetime

# ── Configuration ──────────────────────────────────────────────────────────
DRY_RUN = "--run" not in sys.argv
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
# Resolves to database/app.db once moved to database/migrations/
SQLITE_PATH = os.path.join(os.path.dirname(SCRIPT_DIR), "app.db")

# Load .env from project root (two levels up)
env_path = os.path.join(os.path.dirname(os.path.dirname(SCRIPT_DIR)), '.env')
if os.path.exists(env_path):
    with open(env_path, 'r') as f:
        for line in f:
            line = line.strip()
            if line and '=' in line and not line.startswith('#'):
                k, v = line.split('=', 1)
                os.environ.setdefault(k.strip(), v.strip())

MYSQL_HOST = os.environ.get('DB_HOST')
MYSQL_PORT = int(os.environ.get('DB_PORT', 3306))
MYSQL_USER = os.environ.get('DB_USER')
MYSQL_PASS = os.environ.get('DB_PASS')
MYSQL_DB   = os.environ.get('DB_NAME', 'testdb')

# ── Table insertion order (respects FK dependencies) ───────────────────────
# tenants must be first. Then tables with no inter-table FKs, then dependent ones.
# The order below is topologically sorted by FK references.

# Tables that have tenant_id (from AbstractBaseModel or explicit)
TENANT_TABLES_ORDERED = [
    "tenants",              # Must be first — everything references this
    "users",                # FK: tenant_id
    "clusters",             # FK: tenant_id
    "towers",               # FK: cluster_id, tenant_id
    "flats",                # FK: tower_id, cluster_id, tenant_id
    "residents",            # FK: user_id, cluster_id, tower_id, flat_id, tenant_id
    "facilities",           # FK: tenant_id
    "bookings",             # FK: facility_id, resident_id, cluster_id, tower_id, flat_id, tenant_id
    "attendances",          # FK: facility_id, resident_id, cluster_id, tower_id, flat_id, device_id, tenant_id
    "notices",              # FK: created_by (users.id), tenant_id
    "audit_logs",           # FK: user_id, tenant_id
    "complaints",           # FK: resident_id, tenant_id
    "qr_codes",             # FK: facility_id, user_id, tenant_id
    "email_settings",       # FK: tenant_id
    "app_settings",         # FK: tenant_id
    "service_request_fields",  # FK: facility_id, tenant_id
    "service_requests",     # FK: facility_id, resident_id, approver_id, tenant_id
    "demo_enquiries",       # FK: tenant_id
    "contact_requests",     # FK: requester_id, requested_id, tenant_id
    "notifications",        # FK: user_id, tenant_id
    "device_integrations",  # FK: tenant_id
    "devices",              # FK: cluster_id, tower_id, integration_id, tenant_id
    "device_logs",          # FK: device_id, tenant_id
    "visitors",             # FK: resident_id, tenant_id
    "visitor_entries",      # FK: visitor_id, resident_id, flat_id, tower_id, cluster_id, security_guard_id, tenant_id
    "visitor_exits",        # FK: visitor_entry_id, tenant_id
    "visitor_approvals",    # FK: visitor_entry_id, resident_id, tenant_id
    "visitor_photos",       # FK: visitor_id, visitor_entry_id, tenant_id
    "visitor_notifications",# FK: user_id, visitor_entry_id, tenant_id
    "visitor_audits",       # FK: visitor_entry_id, tenant_id
    "visitor_blacklists",   # FK: visitor_id, blocked_by, tenant_id
    "visitor_qr_passes",    # FK: resident_id, tenant_id
    "visitor_otp_passes",   # FK: resident_id, tenant_id
    "visitor_settings",     # FK: tenant_id
    "role_menu_permissions",# FK: tenant_id
    "parking_slots",        # FK: assigned_resident_id, cluster_id, tenant_id
    "parking_transactions", # FK: slot_id, resident_id, visitor_entry_id, guard_id, tenant_id
    "parking_settings",     # FK: tenant_id
    "parking_zones",        # FK: cluster_id, tenant_id
]

def get_sqlite_conn():
    if not os.path.exists(SQLITE_PATH):
        print(f"ERROR: SQLite database not found at {SQLITE_PATH}")
        sys.exit(1)
    conn = sqlite3.connect(SQLITE_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def get_mysql_conn():
    import pymysql
    import certifi
    import ssl as ssl_mod
    ssl_ctx = ssl_mod.create_default_context(cafile=certifi.where())
    conn = pymysql.connect(
        host=MYSQL_HOST, port=MYSQL_PORT,
        user=MYSQL_USER, password=MYSQL_PASS,
        database=MYSQL_DB, ssl=ssl_ctx,
        charset='utf8mb4',
        autocommit=False
    )
    return conn

def get_table_columns(sqlite_cur, table_name):
    """Get column names for a SQLite table."""
    sqlite_cur.execute(f"PRAGMA table_info(`{table_name}`)")
    return [row[1] for row in sqlite_cur.fetchall()]

def get_mysql_table_columns(mysql_cur, table_name):
    """Get column names for a MySQL table."""
    mysql_cur.execute(f"SHOW COLUMNS FROM `{table_name}`")
    return [row[0] for row in mysql_cur.fetchall()]

def table_exists_sqlite(sqlite_cur, table_name):
    sqlite_cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table_name,))
    return sqlite_cur.fetchone() is not None

def table_exists_mysql(mysql_cur, table_name):
    mysql_cur.execute("SHOW TABLES LIKE %s", (table_name,))
    return mysql_cur.fetchone() is not None

def main():
    print("=" * 70)
    print("  MIGRATION: Default Tenant data from app.db → testdb")
    print(f"  Mode: {'DRY RUN (no changes)' if DRY_RUN else '*** LIVE RUN ***'}")
    print(f"  SQLite: {SQLITE_PATH}")
    print(f"  MySQL:  {MYSQL_USER}@{MYSQL_HOST}:{MYSQL_PORT}/{MYSQL_DB}")
    print("=" * 70)
    print()

    # ── Step 1: Connect to SQLite ──
    sqlite_conn = get_sqlite_conn()
    sqlite_cur = sqlite_conn.cursor()

    # ── Step 2: Find Default Tenant ID in SQLite ──
    sqlite_cur.execute("SELECT id, name FROM tenants")
    all_tenants = sqlite_cur.fetchall()
    print("Tenants in app.db:")
    default_tenant_id = None
    for t in all_tenants:
        marker = ""
        if t['name'].strip().lower() == 'default tenant':
            default_tenant_id = t['id']
            marker = " ← SELECTED"
        print(f"  ID={t['id']}, Name='{t['name']}'{marker}")

    if default_tenant_id is None:
        print("\nERROR: No tenant named 'Default Tenant' found in app.db!")
        print("Available tenant names:", [t['name'] for t in all_tenants])
        sqlite_conn.close()
        sys.exit(1)

    print(f"\nDefault Tenant ID (source): {default_tenant_id}")
    print()

    # ── Step 3: Inventory what we'll copy ──
    print("─── DATA INVENTORY ───")
    inventory = {}
    for table in TENANT_TABLES_ORDERED:
        if not table_exists_sqlite(sqlite_cur, table):
            print(f"  {table}: SKIPPED (table does not exist in SQLite)")
            continue

        cols = get_table_columns(sqlite_cur, table)
        has_tenant_id = 'tenant_id' in cols

        if table == 'tenants':
            sqlite_cur.execute(f"SELECT * FROM `{table}` WHERE id = ?", (default_tenant_id,))
        elif has_tenant_id:
            sqlite_cur.execute(f"SELECT * FROM `{table}` WHERE tenant_id = ?", (default_tenant_id,))
        else:
            # No tenant_id — skip (shouldn't copy global/system tables)
            print(f"  {table}: SKIPPED (no tenant_id column)")
            continue

        rows = sqlite_cur.fetchall()
        inventory[table] = {
            'rows': rows,
            'cols': cols,
            'has_tenant_id': has_tenant_id,
            'count': len(rows)
        }
        print(f"  {table}: {len(rows)} rows to copy")

    total_rows = sum(v['count'] for v in inventory.values())
    print(f"\n  TOTAL: {total_rows} rows across {len(inventory)} tables")
    print()

    if total_rows == 0:
        print("Nothing to copy. Exiting.")
        sqlite_conn.close()
        return

    if DRY_RUN:
        print("─── DRY RUN COMPLETE ───")
        print("To execute the actual migration, run:")
        print("  python migrate_default_tenant.py --run")
        sqlite_conn.close()
        return

    # ── Step 4: Connect to MySQL and begin migration ──
    print("─── CONNECTING TO MYSQL ───")
    mysql_conn = get_mysql_conn()
    mysql_cur = mysql_conn.cursor()

    # Check if Default Tenant already exists in MySQL by name
    mysql_cur.execute("SELECT id, name FROM tenants WHERE name = %s", ('Default Tenant',))
    existing = mysql_cur.fetchone()
    if existing:
        print(f"\nWARNING: 'Default Tenant' already exists in testdb with ID={existing[0]}!")
        print("To avoid duplicate data, aborting.")
        print("If you want to re-migrate, first delete the tenant from testdb.")
        mysql_cur.close()
        mysql_conn.close()
        sqlite_conn.close()
        sys.exit(1)

    # Build old_id → new_id mappings per table (IDs may differ in MySQL due to auto_increment)
    id_map = {}  # table_name -> {old_id: new_id}

    try:
        mysql_cur.execute("SET FOREIGN_KEY_CHECKS = 0")
        mysql_cur.execute("SET SESSION sql_mode = ''")  # Relax strict mode for data compatibility

        print("\n─── INSERTING DATA ───")
        for table in TENANT_TABLES_ORDERED:
            if table not in inventory:
                continue

            info = inventory[table]
            rows = info['rows']
            if not rows:
                continue

            # Check table exists in MySQL
            if not table_exists_mysql(mysql_cur, table):
                print(f"  {table}: SKIPPED (table does not exist in MySQL)")
                continue

            # Get MySQL columns to find common columns
            mysql_cols = get_mysql_table_columns(mysql_cur, table)
            sqlite_cols = info['cols']

            # Use intersection of columns (in SQLite order, but only those that exist in MySQL)
            common_cols = [c for c in sqlite_cols if c in mysql_cols]

            if 'id' not in common_cols:
                print(f"  {table}: SKIPPED (no 'id' column)")
                continue

            id_map[table] = {}
            inserted = 0
            skipped = 0

            for row in rows:
                row_dict = dict(row)

                # Build values for common columns, keeping original IDs
                # We INSERT with explicit ID to maintain FK references
                col_names = []
                col_values = []
                for c in common_cols:
                    val = row_dict.get(c)
                    col_names.append(f"`{c}`")
                    col_values.append(val)

                placeholders = ", ".join(["%s"] * len(col_names))
                cols_str = ", ".join(col_names)

                insert_sql = f"INSERT INTO `{table}` ({cols_str}) VALUES ({placeholders})"

                try:
                    mysql_cur.execute(insert_sql, col_values)
                    new_id = mysql_cur.lastrowid if mysql_cur.lastrowid else row_dict.get('id')
                    id_map[table][row_dict.get('id')] = new_id
                    inserted += 1
                except Exception as e:
                    err_str = str(e)
                    if 'Duplicate entry' in err_str:
                        skipped += 1
                        # Still record the mapping for FK resolution
                        id_map[table][row_dict.get('id')] = row_dict.get('id')
                    else:
                        print(f"  {table}: ERROR inserting row ID={row_dict.get('id')}: {e}")
                        raise

            print(f"  {table}: {inserted} inserted, {skipped} skipped (duplicates)")

        # Commit
        mysql_conn.commit()
        print("\n─── MIGRATION COMMITTED SUCCESSFULLY ───")

    except Exception as e:
        print(f"\n!!! ERROR: {e}")
        print("Rolling back all changes...")
        mysql_conn.rollback()
        raise
    finally:
        mysql_cur.execute("SET FOREIGN_KEY_CHECKS = 1")
        mysql_cur.close()
        mysql_conn.close()
        sqlite_conn.close()

    # ── Step 5: Verification ──
    print("\n─── VERIFICATION ───")
    verify_conn = get_mysql_conn()
    verify_cur = verify_conn.cursor()
    verify_cur.execute("SELECT id, name FROM tenants WHERE name = %s", ('Default Tenant',))
    tenant_row = verify_cur.fetchone()
    if tenant_row:
        print(f"  ✓ Default Tenant exists in testdb: ID={tenant_row[0]}, Name='{tenant_row[1]}'")

        # Count rows per table
        for table in TENANT_TABLES_ORDERED:
            if table not in inventory:
                continue
            if not table_exists_mysql(verify_cur, table):
                continue
            try:
                mysql_verify_cols = get_mysql_table_columns(verify_cur, table)
                if table == 'tenants':
                    verify_cur.execute(f"SELECT COUNT(*) FROM `{table}` WHERE id = %s", (tenant_row[0],))
                elif 'tenant_id' in mysql_verify_cols:
                    verify_cur.execute(f"SELECT COUNT(*) FROM `{table}` WHERE tenant_id = %s", (tenant_row[0],))
                else:
                    continue
                count = verify_cur.fetchone()[0]
                expected = inventory[table]['count']
                status = "✓" if count >= expected else "✗"
                print(f"  {status} {table}: {count} rows (expected {expected})")
            except Exception as e:
                print(f"  ? {table}: verification error: {e}")
    else:
        print("  ✗ Default Tenant NOT found in testdb after migration!")

    verify_cur.close()
    verify_conn.close()

    print("\nDone!")


if __name__ == "__main__":
    main()
