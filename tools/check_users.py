import os
import sys
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(project_root)
sys.path.append(os.path.join(project_root, 'database'))

import os
import sys
sys.path.append(os.getcwd())
from app import create_app
from app.models import db, User
from werkzeug.security import check_password_hash, generate_password_hash

app = create_app()
with app.app_context():
    with open("user_debug.txt", "w") as f:
        f.write("=== DB USER DEBUG ===\n")
        # Query developer globally
        dev = User.query.execution_options(skip_tenant_filter=True).filter_by(username='developer').first()
        if dev:
            f.write(f"Developer user found:\n")
            f.write(f" - ID: {dev.id}\n")
            f.write(f" - Username: {dev.username}\n")
            f.write(f" - Role: {dev.role}\n")
            f.write(f" - Tenant ID: {dev.tenant_id}\n")
            f.write(f" - Password Hash: {dev.password_hash}\n")
            
            # Check password
            pw_ok = check_password_hash(dev.password_hash, 'developer123')
            f.write(f" - Password 'developer123' check: {pw_ok}\n")
        else:
            f.write("Developer user NOT found in database!\n")
            
        # Count total users
        all_users = User.query.execution_options(skip_tenant_filter=True).all()
        f.write(f"\nTotal users in DB: {len(all_users)}\n")
        for u in all_users:
            f.write(f" - {u.username} ({u.role}), Tenant: {u.tenant_id}, Status: {u.status}\n")
            
        # Force create developer if missing
        if not dev:
            f.write("\nAttempting to force create developer user...\n")
            try:
                new_dev = User(
                    username='developer',
                    email='clusterfms@gmail.com',
                    password_hash=generate_password_hash('developer123'),
                    role='Developer',
                    status='Active',
                    tenant_id=None
                )
                db.session.add(new_dev)
                db.session.commit()
                f.write("Successfully force-created developer user!\n")
            except Exception as e:
                db.session.rollback()
                f.write(f"Error force-creating: {e}\n")
