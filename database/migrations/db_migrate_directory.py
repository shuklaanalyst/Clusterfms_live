import os
import sys
project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.append(project_root)
sys.path.append(os.path.join(project_root, 'database'))

import os
import sys

# Add project root to path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from app import create_app
from app.models import db

def run_migration():
    app = create_app()
    with app.app_context():
        engine_name = db.engine.name
        print(f"Database engine in use: {engine_name}")
        
        try:
            print("Creating all tables defined in models...")
            db.create_all()
            print("Success: Database schema updated. New tables synchronized successfully.")
        except Exception as e:
            print(f"Error syncing schema: {e}")
            sys.exit(1)

if __name__ == '__main__':
    run_migration()
