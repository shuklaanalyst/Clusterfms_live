import os
import sys
import shutil
import sqlite3
import pymysql
from datetime import datetime, date, time

# Add project root to python path
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(project_root)

# Import app to access DB config
from app import create_app

def backup_sqlite(db_path, backup_dir):
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_file = os.path.join(backup_dir, f"backup_sqlite_{timestamp}.db")
    print(f"Backing up SQLite database from {db_path} to {backup_file}...")
    try:
        shutil.copy2(db_path, backup_file)
        print("SQLite backup completed successfully.")
        return backup_file
    except Exception as e:
        print(f"Error copying SQLite database: {e}")
        return None

def backup_tidb(db_uri, backup_dir):
    from db_config import DB_HOST, DB_PORT, DB_USER, DB_PASS, DB_NAME
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_file = os.path.join(backup_dir, f"backup_tidb_{timestamp}.sql")
    print(f"Backing up TiDB database to {backup_file}...")
    
    try:
        conn = pymysql.connect(
            host=DB_HOST,
            port=DB_PORT,
            user=DB_USER,
            password=DB_PASS,
            database=DB_NAME,
            ssl={"ssl": {}}
        )
        with conn.cursor() as cur:
            with open(backup_file, "w", encoding="utf-8") as f:
                f.write(f"-- TiDB Database Backup\n")
                f.write(f"-- Generated on: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n")
                f.write("SET FOREIGN_KEY_CHECKS = 0;\n\n")
                
                cur.execute("SHOW TABLES;")
                tables = [r[0] for r in cur.fetchall()]
                
                for table in tables:
                    # Write CREATE TABLE DDL
                    cur.execute(f"SHOW CREATE TABLE `{table}`;")
                    create_sql = cur.fetchone()[1]
                    f.write(f"DROP TABLE IF EXISTS `{table}`;\n")
                    f.write(f"{create_sql};\n\n")
                    
                    # Fetch all rows
                    cur.execute(f"SELECT * FROM `{table}`;")
                    rows = cur.fetchall()
                    if not rows:
                        continue
                        
                    # Get columns
                    cur.execute(f"DESCRIBE `{table}`;")
                    columns = [col[0] for col in cur.fetchall()]
                    cols_str = ", ".join([f"`{c}`" for c in columns])
                    
                    f.write(f"-- Data for {table}\n")
                    for row in rows:
                        val_list = []
                        for val in row:
                            if val is None:
                                val_list.append("NULL")
                            elif isinstance(val, (int, float)):
                                val_list.append(str(val))
                            elif isinstance(val, (datetime, date, time)):
                                val_list.append(f"'{val}'")
                            elif isinstance(val, bytes):
                                val_list.append(f"0x{val.hex()}")
                            else:
                                escaped = conn.escape_string(str(val))
                                val_list.append(f"'{escaped}'")
                        vals_str = ", ".join(val_list)
                        f.write(f"INSERT INTO `{table}` ({cols_str}) VALUES ({vals_str});\n")
                    f.write("\n")
                f.write("SET FOREIGN_KEY_CHECKS = 1;\n")
        conn.close()
        print("TiDB backup completed successfully.")
        return backup_file
    except Exception as e:
        print(f"Error backing up TiDB database: {e}")
        return None

def upload_to_gdrive(file_path, service_account_info_str, folder_id):
    import json
    try:
        from google.oauth2 import service_account
        from googleapiclient.discovery import build
        from googleapiclient.http import MediaFileUpload
    except ImportError:
        print("Google API client libraries not installed. Please run pip install -r requirements.txt")
        return None

    try:
        service_account_info = json.loads(service_account_info_str)
        credentials = service_account.Credentials.from_service_account_info(
            service_account_info,
            scopes=["https://www.googleapis.com/auth/drive.file"]
        )
        service = build("drive", "v3", credentials=credentials)
        
        file_metadata = {
            "name": os.path.basename(file_path),
            "parents": [folder_id] if folder_id else []
        }
        media = MediaFileUpload(file_path, mimetype="application/octet-stream", resumable=True)
        
        uploaded_file = service.files().create(
            body=file_metadata,
            media_body=media,
            fields="id"
        ).execute()
        
        file_id = uploaded_file.get("id")
        print(f"File uploaded to Google Drive. File ID: {file_id}")
        return file_id
    except Exception as e:
        print(f"Google Drive Upload Error: {e}")
        return None

def run_backup():
    app = create_app()
    backup_file = None
    
    with app.app_context():
        from app.models import AppSetting
        db_uri = app.config['SQLALCHEMY_DATABASE_URI']
        
        # Load GDrive and Retention Configurations from AppSetting
        gdrive_enabled_row = AppSetting.query.execution_options(skip_tenant_filter=True).filter_by(key='backup_gdrive_enabled', tenant_id=None).first()
        gdrive_enabled = gdrive_enabled_row.value == 'True' if gdrive_enabled_row else False
        
        gdrive_sa_row = AppSetting.query.execution_options(skip_tenant_filter=True).filter_by(key='backup_gdrive_sa_json', tenant_id=None).first()
        gdrive_sa_json = gdrive_sa_row.value if gdrive_sa_row else ''
        
        gdrive_folder_row = AppSetting.query.execution_options(skip_tenant_filter=True).filter_by(key='backup_gdrive_folder_id', tenant_id=None).first()
        gdrive_folder_id = gdrive_folder_row.value if gdrive_folder_row else ''
        
        delete_local_row = AppSetting.query.execution_options(skip_tenant_filter=True).filter_by(key='backup_delete_local_after_upload', tenant_id=None).first()
        delete_local = delete_local_row.value == 'True' if delete_local_row else False
        
        retention_row = AppSetting.query.execution_options(skip_tenant_filter=True).filter_by(key='backup_retention_limit', tenant_id=None).first()
        retention_limit = int(retention_row.value) if retention_row and retention_row.value.isdigit() else 10

    backup_dir = os.path.join(project_root, "backups")
    os.makedirs(backup_dir, exist_ok=True)
    
    if db_uri.startswith("sqlite:"):
        db_path = os.path.join(project_root, "instance", "app.db")
        if not os.path.exists(db_path):
            db_path = os.path.join(project_root, "app.db")
        backup_file = backup_sqlite(db_path, backup_dir)
    else:
        backup_file = backup_tidb(db_uri, backup_dir)
        
    if backup_file and os.path.exists(backup_file):
        uploaded_id = None
        if gdrive_enabled and gdrive_sa_json:
            print("Google Drive backup is enabled. Uploading...")
            uploaded_id = upload_to_gdrive(backup_file, gdrive_sa_json, gdrive_folder_id)
            
            if uploaded_id and delete_local:
                print("Deleting local backup file after successful Google Drive upload...")
                try:
                    os.remove(backup_file)
                    backup_file = None
                except Exception as e:
                    print(f"Error removing local backup file: {e}")

        # Enforce retention limit for remaining local backup files
        if not delete_local or not uploaded_id:
            try:
                files = [os.path.join(backup_dir, f) for f in os.listdir(backup_dir) if f.startswith("backup_sqlite_") or f.startswith("backup_tidb_")]
                # Sort by creation/modification time ascending (oldest first)
                files.sort(key=os.path.getmtime)
                if len(files) > retention_limit:
                    to_delete = files[:len(files) - retention_limit]
                    for f in to_delete:
                        print(f"Retention limit exceeded. Deleting old backup: {f}")
                        os.remove(f)
            except Exception as e:
                print(f"Error cleaning up old backups: {e}")
                
    return backup_file

if __name__ == '__main__':
    run_backup()
