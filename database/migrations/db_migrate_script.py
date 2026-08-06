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
    queries = [
        "ALTER TABLE facilities ADD COLUMN category VARCHAR(50) DEFAULT 'Other'",
        "ALTER TABLE facilities ADD COLUMN booking_charges DECIMAL(10,2) DEFAULT 0.0",
        "ALTER TABLE facilities ADD COLUMN deposit DECIMAL(10,2) DEFAULT 0.0",
        "ALTER TABLE facilities ADD COLUMN first_half_start TIME DEFAULT '08:00:00'",
        "ALTER TABLE facilities ADD COLUMN first_half_end TIME DEFAULT '14:00:00'",
        "ALTER TABLE facilities ADD COLUMN second_half_start TIME DEFAULT '14:00:00'",
        "ALTER TABLE facilities ADD COLUMN second_half_end TIME DEFAULT '22:00:00'"
    ]
    for q in queries:
        try:
            db.session.execute(text(q))
            print(f"Success: {q}")
        except Exception as e:
            print(f"Skipped/Failed: {q} - {e}")
    db.session.commit()
    print("DB schema update routine completed.")
