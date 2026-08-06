import os
import sys
project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.append(project_root)
sys.path.append(os.path.join(project_root, 'database'))

import sys
import os
sys.path.append(os.getcwd())

from app import create_app
from app.models import db, User
from werkzeug.security import check_password_hash, generate_password_hash

app = create_app()

def migrate_passwords():
    with app.app_context():
        users = User.query.filter_by(role='users').all()
        print(f"Found {len(users)} users with role 'users'. Starting migration check...")
        
        migrated_count = 0
        for user in users:
            resident = user.resident
            if not resident:
                print(f"Skipping User ID {user.id} ({user.username}): No resident profile found.")
                continue
            
            mobile = resident.mobile.strip()
            name = resident.name.strip()
            first_name = name.split()[0].capitalize() if name else "User"
            
            # 1. Check if already matches mobile number
            if check_password_hash(user.password_hash, mobile):
                print(f"User {user.username} ({name}): Already matches mobile number. No change.")
                continue
            
            # 2. Check if matches legacy default 'resident123'
            is_legacy_default = False
            matched_pwd = None
            
            if check_password_hash(user.password_hash, 'resident123'):
                is_legacy_default = True
                matched_pwd = 'resident123'
                print(f"User {user.username} ({name}): Matches legacy default 'resident123'. Migrating...")
            else:
                # 3. Check if matches first_name@XXXX
                print(f"Checking first_name@XXXX pattern for User {user.username} ({name})...")
                for i in range(1000, 10000):
                    candidate = f"{first_name}@{i}"
                    if check_password_hash(user.password_hash, candidate):
                        is_legacy_default = True
                        matched_pwd = candidate
                        print(f"User {user.username} ({name}): Matches default pattern '{candidate}'. Migrating...")
                        break
            
            if is_legacy_default:
                # Update password to mobile number
                user.password_hash = generate_password_hash(mobile)
                db.session.commit()
                migrated_count += 1
            else:
                print(f"User {user.username} ({name}): Password hash does not match legacy default patterns. Assuming custom password. Left unchanged.")
                
        print(f"Migration complete. Migrated {migrated_count} users.")

if __name__ == '__main__':
    migrate_passwords()
