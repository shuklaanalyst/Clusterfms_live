import os
import sys
project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.append(project_root)
sys.path.append(os.path.join(project_root, 'database'))

import os, sys
sys.path.append(os.getcwd())
from app import create_app
from app.models import db, User, VisitorSetting
from werkzeug.security import generate_password_hash
import json

app = create_app()
with app.app_context():
    print("Initializing Visitor Management System (VMS) database migrations...")
    
    # Create all newly defined tables
    db.create_all()
    print("Database tables created successfully (if they didn't exist).")
    
    # 1. Seed Guard User
    print("Checking for Security Guard user...")
    guard_user = User.query.filter_by(username='guard').first()
    if not guard_user:
        guard_user = User(
            username='guard',
            email='guard@smartcity.com',
            password_hash=generate_password_hash('guard123'),
            role='Security Guard',
            status='Active'
        )
        db.session.add(guard_user)
        print("Default Guard user 'guard' (password: guard123) added.")
    else:
        print("Guard user already exists.")
        
    # 2. Seed Default Settings
    print("Checking default settings...")
    default_settings = {
        'enable_visitor_approval': 'Yes',
        'enable_photo_capture': 'Yes',
        'enable_qr': 'Yes',
        'enable_otp': 'Yes',
        'allow_walk_in': 'Yes',
        'max_visitor_duration': '12',
        'visitor_categories': json.dumps(["Guest", "Delivery", "Service Provider", "Daily Help", "Emergency", "Walk-in"]),
        'id_types': json.dumps(["Aadhaar Card", "PAN Card", "Driving License", "Voter ID", "Passport", "Company ID"]),
        'purpose_master': json.dumps(["Meeting", "Delivery", "Maintenance/Repair", "Social Visit", "Daily Help Attendance", "Official Work", "Emergency Response"]),
        'delivery_companies': json.dumps(["Amazon", "Flipkart", "Swiggy", "Zomato", "Blinkit", "Zepto", "BigBasket", "Dunzo", "Delhivery", "Blue Dart", "Courier", "Custom Delivery"]),
        'service_categories': json.dumps(["Electrician", "Plumber", "Housekeeping", "Painter", "Interior", "Internet", "Gas", "Carpenter", "Appliance Repair", "AC Service", "Other"]),
        'notification_settings': json.dumps({"app": True, "email": True, "sms": True, "whatsapp": False}),
        'auto_checkout_time': '22:00',
        'visitor_retention_period': '180',
        'ringing_timeout': '60'
    }
    
    for key, val in default_settings.items():
        setting = VisitorSetting.query.filter_by(key=key).first()
        if not setting:
            setting = VisitorSetting(key=key, value=val)
            db.session.add(setting)
            print(f"Seeded setting: {key} = {val[:40]}")
        else:
            print(f"Setting already exists: {key}")
            
    db.session.commit()
    print("VMS database migration and seeding completed successfully.")
