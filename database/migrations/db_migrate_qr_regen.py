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
    # Attempt to add the allow_qr_regen column for MySQL/TiDB
    # If using SQLite locally, try BOOLEAN or TINYINT
    queries = [
        "ALTER TABLE users ADD COLUMN allow_qr_regen TINYINT(1) DEFAULT 0",
        "ALTER TABLE users ADD COLUMN allow_qr_regen BOOLEAN DEFAULT FALSE"
    ]
    for q in queries:
        try:
            db.session.execute(text(q))
            db.session.commit()
            print(f"Success: {q}")
            break # If one succeeds, we're done
        except Exception as e:
            db.session.rollback()
            print(f"Skipped/Failed: {q} - {e}")
    
    print("Database migration completed.")
