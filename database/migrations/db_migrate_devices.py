import os
import sys
project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.append(project_root)
sys.path.append(os.path.join(project_root, 'database'))

import os, sys
sys.path.append(os.getcwd())
from app import create_app
from app.models import db
from sqlalchemy import text

app = create_app()
with app.app_context():
    # 1. Create any new tables (device_integrations, devices, device_logs)
    db.create_all()
    print("Created new database tables.")

    # 2. Add new columns to the existing attendances table
    alter_queries = [
        "ALTER TABLE attendances ADD COLUMN attendance_source VARCHAR(50) DEFAULT 'Manual'",
        "ALTER TABLE attendances ADD COLUMN device_id INT NULL",
        "ALTER TABLE attendances ADD COLUMN capture_method VARCHAR(50) NULL",
        "ALTER TABLE attendances ADD COLUMN sync_status VARCHAR(30) DEFAULT 'Synced'",
        "ALTER TABLE attendances ADD COLUMN vendor VARCHAR(50) NULL",
        "ALTER TABLE attendances ADD COLUMN raw_payload TEXT NULL"
    ]
    
    for q in alter_queries:
        try:
            db.session.execute(text(q))
            print(f"Success: {q}")
        except Exception as e:
            print(f"Skipped/Failed: {q} - {e}")
            
    db.session.commit()
    print("Database migration completed successfully.")
