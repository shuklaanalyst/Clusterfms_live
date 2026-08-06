import os
import sys
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(project_root)
sys.path.append(os.path.join(project_root, 'database'))

from app import create_app
from app.extensions import db

app = create_app()
with app.app_context():
    result = db.session.execute('SELECT username, role FROM users')
    for row in result:
        print(row)
