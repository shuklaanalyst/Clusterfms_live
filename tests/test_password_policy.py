import os
import sys
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(project_root)
sys.path.append(os.path.join(project_root, 'database'))

import os
import sys
sys.path.append(os.getcwd())

import unittest
from unittest.mock import patch
from app import create_app
from app.models import db, User, Resident, Cluster, Tower, Flat
from werkzeug.security import generate_password_hash, check_password_hash

class PasswordPolicyTestCase(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.app.config['WTF_CSRF_ENABLED'] = False
        self.app.config['TESTING'] = True
        self.client = self.app.test_client()
        self.app_context = self.app.app_context()
        self.app_context.push()
        
        # Keep track of records we add during testing to clean up
        self.test_user_ids = []
        self.test_resident_ids = []
        
        # Ensure we have active cluster, tower, and flat for creating residents
        self.cluster = Cluster.query.filter_by(status='Active').first()
        if not self.cluster:
            self.cluster = Cluster(name="Test Cluster", description="For tests", status="Active")
            db.session.add(self.cluster)
            db.session.commit()
            
        self.tower = Tower.query.filter_by(cluster_id=self.cluster.id, status='Active').first()
        if not self.tower:
            self.tower = Tower(name="Test Tower", cluster_id=self.cluster.id, floors_count=5, status="Active")
            db.session.add(self.tower)
            db.session.commit()
            
        self.flat = Flat.query.filter_by(tower_id=self.tower.id, is_active=True).first()
        if not self.flat:
            self.flat = Flat(flat_number="999", flat_type="2BHK", area=1000, owner_name="Owner Test", status="Vacant", tower_id=self.tower.id, cluster_id=self.cluster.id)
            db.session.add(self.flat)
            db.session.commit()

    def tearDown(self):
        db.session.rollback()
        # Clean up any created test users/residents
        for rid in self.test_resident_ids:
            res = db.session.get(Resident, rid)
            if res:
                db.session.delete(res)
        for uid in self.test_user_ids:
            user = db.session.get(User, uid)
            if user:
                db.session.delete(user)
        db.session.commit()
        self.app_context.pop()

    def login_as_admin(self):
        admin_user = User.query.filter_by(role='SUPER ADMIN').first()
        with self.client.session_transaction() as sess:
            sess['_user_id'] = str(admin_user.id)
            sess['_fresh'] = True

    def test_resident_creation_sets_mobile_as_default_password(self):
        self.login_as_admin()
        
        # Create a new resident
        unique_mobile = "9988776655"
        unique_email = "testresident@domain.com"
        
        # Ensure clean state
        existing_user = User.query.filter_by(username=unique_mobile).first()
        if existing_user:
            db.session.delete(existing_user)
            db.session.commit()
            
        form_data = {
            'name': 'Test Resident Mobile Pwd',
            'role': 'users',
            'login_id_type': 'mobile',
            'mobile': unique_mobile,
            'email': unique_email,
            'cluster_id': self.cluster.id,
            'tower_id': self.tower.id,
            'flat_id': self.flat.id,
            'type': 'Owner',
            'family_members_raw': '',
            'vehicle_details_raw': '',
            'emergency_contact': '',
            'status': 'Active'
        }
        
        response = self.client.post('/masters/residents/create', data=form_data, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        
        # Verify user account created with mobile number as password
        user = User.query.filter_by(username=unique_mobile).first()
        self.assertIsNotNone(user)
        self.test_user_ids.append(user.id)
        
        # Check password hash matches the mobile number
        self.assertTrue(check_password_hash(user.password_hash, unique_mobile))
        
        resident = Resident.query.filter_by(mobile=unique_mobile).first()
        self.assertIsNotNone(resident)
        self.test_resident_ids.append(resident.id)

    def test_admin_creation_sets_random_password(self):
        self.login_as_admin()
        
        # Create an admin user through resident creation form
        unique_mobile = "9988776656"
        unique_email = "testadminpwd@domain.com"
        
        form_data = {
            'name': 'Test Admin Custom Pwd',
            'role': 'admin',
            'login_id_type': 'email',
            'mobile': unique_mobile,
            'email': unique_email,
            'cluster_id': self.cluster.id,
            'tower_id': self.tower.id,
            'flat_id': self.flat.id,
            'type': 'Owner',
            'family_members_raw': '',
            'vehicle_details_raw': '',
            'emergency_contact': '',
            'status': 'Active'
        }
        
        response = self.client.post('/masters/residents/create', data=form_data, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        
        # Verify user account created
        user = User.query.filter_by(username=unique_email).first()
        self.assertIsNotNone(user)
        self.test_user_ids.append(user.id)
        
        # Password hash should NOT match the mobile number
        self.assertFalse(check_password_hash(user.password_hash, unique_mobile))
        # Password hash should NOT match default password resident123
        self.assertFalse(check_password_hash(user.password_hash, 'resident123'))
        
        resident = Resident.query.filter_by(mobile=unique_mobile).first()
        self.assertIsNotNone(resident)
        self.test_resident_ids.append(resident.id)

    @patch('app.utils.email.send_system_email')
    def test_send_credentials_sends_mobile_if_default(self, mock_send_email):
        self.login_as_admin()
        
        # Create user with password matching mobile
        unique_mobile = "9988776658"
        unique_email = "testdefaultpwd@domain.com"
        
        # Ensure clean state
        existing_user = User.query.filter_by(username=unique_mobile).first()
        if existing_user:
            db.session.delete(existing_user)
            db.session.commit()
            
        user = User(
            username=unique_mobile,
            password_hash=generate_password_hash(unique_mobile),
            role='users',
            email=unique_email,
            status='Active'
        )
        db.session.add(user)
        db.session.flush()
        self.test_user_ids.append(user.id)
        
        resident = Resident(
            name="Default Pwd User",
            user_id=user.id,
            cluster_id=self.cluster.id,
            tower_id=self.tower.id,
            flat_id=self.flat.id,
            type='Owner',
            mobile=unique_mobile,
            email=unique_email,
            family_members='[]',
            vehicle_details='[]',
            status='Active'
        )
        db.session.add(resident)
        db.session.commit()
        self.test_resident_ids.append(resident.id)
        
        # Call send credentials endpoint
        response = self.client.post(f'/masters/residents/send-credentials/{resident.id}', follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        
        # Verify mock email was called with the mobile number
        mock_send_email.assert_called_once()
        call_args = mock_send_email.call_args[0]
        recipient = call_args[0]
        subject = call_args[1]
        body = call_args[2]
        
        self.assertEqual(recipient, resident.email)
        self.assertIn("Smart City Facility Hub - Account Credentials", subject)
        self.assertIn(unique_mobile, body)
        self.assertNotIn("[Your custom password]", body)

    @patch('app.utils.email.send_system_email')
    def test_send_credentials_resets_custom_password_to_temp_if_customized(self, mock_send_email):
        self.login_as_admin()
        
        # Create a new test user with a custom password hash
        unique_mobile = "9988776657"
        unique_email = "testcustomemail@domain.com"
        
        custom_password = "MyHighlySecurePassword123!"
        user = User(
            username=unique_mobile,
            password_hash=generate_password_hash(custom_password),
            role='users',
            email=unique_email,
            status='Active'
        )
        db.session.add(user)
        db.session.flush()
        self.test_user_ids.append(user.id)
        
        resident = Resident(
            name="Custom Pwd User",
            user_id=user.id,
            cluster_id=self.cluster.id,
            tower_id=self.tower.id,
            flat_id=self.flat.id,
            type='Owner',
            mobile=unique_mobile,
            email=unique_email,
            family_members='[]',
            vehicle_details='[]',
            status='Active'
        )
        db.session.add(resident)
        db.session.commit()
        self.test_resident_ids.append(resident.id)
        
        # Call send credentials endpoint
        response = self.client.post(f'/masters/residents/send-credentials/{resident.id}', follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        
        # Verify mock email was called
        mock_send_email.assert_called_once()
        body = mock_send_email.call_args[0][2]
        
        self.assertNotIn("[Your custom password]", body)
        self.assertNotIn("Since you have already updated your password", body)
        
        # Verify password in DB was changed and matches the new generated one
        user_after = db.session.get(User, user.id)
        self.assertFalse(check_password_hash(user_after.password_hash, custom_password))
        
        # Check if email body contains a password matching the pattern Custom@XXXX
        import re
        pwd_match = re.search(r'Custom@\d{4}', body)
        self.assertIsNotNone(pwd_match)
        temp_pwd = pwd_match.group(0)
        self.assertTrue(check_password_hash(user_after.password_hash, temp_pwd))

if __name__ == '__main__':
    unittest.main()
