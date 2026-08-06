import os
import sys
project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.append(project_root)
sys.path.append(os.path.join(project_root, 'database'))

sys.path.append(os.getcwd())
from app import create_app
from app.models import db
from sqlalchemy import text

app = create_app()
with app.app_context():
    queries = [
        "ALTER TABLE notices ADD COLUMN attachment_path VARCHAR(255) NULL",
        "ALTER TABLE service_requests ADD COLUMN attachment_path VARCHAR(255) NULL"
    ]
    for q in queries:
        try:
            db.session.execute(text(q))
            print(f"Success: {q}")
        except Exception as e:
            print(f"Skipped/Failed: {q} - {e}")
    db.session.commit()
    print("Database migration completed.")
