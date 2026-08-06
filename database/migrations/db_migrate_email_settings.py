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
    engine_name = db.engine.name
    print(f"Database engine in use: {engine_name}")
    
    if engine_name == 'mysql':
        query = """
        CREATE TABLE IF NOT EXISTS `email_settings` (
            `id` INT AUTO_INCREMENT PRIMARY KEY,
            `gmail_id` VARCHAR(120) NOT NULL,
            `app_password` VARCHAR(255) NOT NULL,
            `sender_name` VARCHAR(100) NOT NULL,
            `created_at` DATETIME DEFAULT CURRENT_TIMESTAMP,
            `updated_at` DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            `created_by` INT NULL,
            `updated_by` INT NULL,
            `is_active` BOOLEAN DEFAULT TRUE,
            `deleted_at` DATETIME NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
        """
    else:
        query = """
        CREATE TABLE IF NOT EXISTS email_settings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            gmail_id VARCHAR(120) NOT NULL,
            app_password VARCHAR(255) NOT NULL,
            sender_name VARCHAR(100) NOT NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            created_by INTEGER NULL,
            updated_by INTEGER NULL,
            is_active BOOLEAN DEFAULT 1,
            deleted_at DATETIME NULL
        );
        """
    
    try:
        db.session.execute(text(query))
        db.session.commit()
        print("Success: email_settings table created successfully.")
    except Exception as e:
        print(f"Error executing migration query: {e}")
        db.session.rollback()
        sys.exit(1)
