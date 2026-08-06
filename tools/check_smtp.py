import os
import sys
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(project_root)
sys.path.append(os.path.join(project_root, 'database'))

import os, sys
sys.path.append(os.getcwd())
from app import create_app
from app.models import db, EmailSetting
app = create_app()
with app.app_context():
    config = EmailSetting.query.first()
    if config:
        print(f"SMTP Configured: ID: {config.gmail_id}, Sender: {config.sender_name}")
    else:
        print("SMTP NOT Configured (No row in email_settings)!")
