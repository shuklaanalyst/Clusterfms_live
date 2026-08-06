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

tables = [
    'users', 'clusters', 'towers', 'flats', 'residents', 
    'facilities', 'bookings', 'attendances', 'notices', 'audit_logs'
]

columns = [
    ("created_at", "DATETIME DEFAULT CURRENT_TIMESTAMP"),
    ("updated_at", "DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP"),
    ("created_by", "INT NULL"),
    ("updated_by", "INT NULL"),
    ("is_active", "BOOLEAN DEFAULT TRUE"),
    ("deleted_at", "DATETIME NULL")
]

with app.app_context():
    for table in tables:
        for col_name, col_type in columns:
            query = f"ALTER TABLE {table} ADD COLUMN {col_name} {col_type}"
            try:
                db.session.execute(text(query))
                print(f"Added {col_name} to {table}")
            except Exception as e:
                # Usually fails because column exists, which is fine
                pass

    db.session.commit()
    print("Soft delete migration script completed.")
