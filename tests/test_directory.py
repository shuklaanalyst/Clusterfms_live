import os
import sys
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(project_root)
sys.path.append(os.path.join(project_root, 'database'))

import os
import sys
sys.path.append(os.getcwd())
import unittest
from app import create_app
from app.models import db, User, Resident, ContactRequest, Notification

class DirectoryTestCase(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.app.config['WTF_CSRF_ENABLED'] = False
        self.client = self.app.test_client()
        self.app_context = self.app.app_context()
        self.app_context.push()
        
    def tearDown(self):
        db.session.rollback()
        self.app_context.pop()
        
    def test_unauthenticated_access(self):
        # Accessing Directory without login should redirect to login (302)
        response = self.client.get('/directory/')
        self.assertEqual(response.status_code, 302)
        
    def test_authenticated_access(self):
        # Find a resident user (regular user role: 'users')
        resident_user = User.query.filter_by(role='users').first()
        if not resident_user:
            self.skipTest("No regular resident user found in database.")
            
        with self.client.session_transaction() as sess:
            sess['_user_id'] = str(resident_user.id)
            sess['_fresh'] = True
            
        response = self.client.get('/directory/')
        self.assertEqual(response.status_code, 200)

    def test_notifications_api(self):
        # Find a resident user
        resident_user = User.query.filter_by(role='users').first()
        if not resident_user:
            self.skipTest("No regular resident user found in database.")
            
        with self.client.session_transaction() as sess:
            sess['_user_id'] = str(resident_user.id)
            sess['_fresh'] = True
            
        # Get notifications list
        response = self.client.get('/directory/api/notifications/recent')
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertIsNotNone(data)
        self.assertIn('unread_count', data)
        self.assertIn('notifications', data)

    def test_contact_request_flow(self):
        # Find two resident users with profile
        residents = Resident.query.filter_by(is_active=True).all()
        active_residents = [r for r in residents if r.user is not None]
        if len(active_residents) < 2:
            self.skipTest("Need at least 2 active residents with user accounts to test request flow.")
            
        res1, res2 = active_residents[0], active_residents[1]
        print(f"DEBUG TEST DIAGNOSTIC: res1={res1.id} (user_id={res1.user_id}, username={res1.user.username}), res2={res2.id} (user_id={res2.user_id}, username={res2.user.username})", flush=True)
            
        # Log in as res1 and request details for res2
        with self.client as c:
            with c.session_transaction() as sess:
                sess['_user_id'] = str(res1.user.id)
                sess['_fresh'] = True
                
            # Remove any existing requests between them to ensure clean test
            ContactRequest.query.filter_by(requester_id=res1.id, requested_id=res2.id).delete()
            db.session.commit()
                
            # Send request
            response = c.post(f'/directory/request-contact/{res2.id}')
            self.assertEqual(response.status_code, 200)
            data = response.get_json()
            self.assertTrue(data['success'])
        
        # Verify database record
        req = ContactRequest.query.filter_by(requester_id=res1.id, requested_id=res2.id, status='Pending').first()
        self.assertIsNotNone(req)
        
        # Verify notification created for res2
        notif = Notification.query.filter_by(user_id=res2.user.id, title="New Contact Details Request").first()
        self.assertIsNotNone(notif)
        
        # Now log in as res2 and approve the request using a fresh client context
        # Clear cached user in 'g' to force Flask-Login to load the new user from the session cookie
        from flask import g
        if hasattr(g, '_login_user'):
            delattr(g, '_login_user')
            
        client2 = self.app.test_client()
        with client2 as c2:
            with c2.session_transaction() as sess:
                sess['_user_id'] = str(res2.user.id)
                sess['_fresh'] = True
                
            # Call approval
            response = c2.post(f'/directory/approve-request/{req.id}', follow_redirects=True)
            self.assertEqual(response.status_code, 200)
        
        # Verify request status changed to Approved
        db.session.refresh(req)
        self.assertEqual(req.status, 'Approved')
        db.session.refresh(req)
        self.assertEqual(req.status, 'Approved')

    def test_contact_request_daily_limit(self):
        # Find 5 active residents with user accounts
        residents = Resident.query.filter_by(is_active=True).all()
        active_residents = [r for r in residents if r.user is not None]
        if len(active_residents) < 5:
            self.skipTest("Need at least 5 active residents with user accounts to test request daily limit.")
            
        res1 = active_residents[0]
        targets = active_residents[1:5] # 4 target residents
        
        # Clean up any existing requests from res1 to targets to ensure starting clean
        ContactRequest.query.filter(
            ContactRequest.requester_id == res1.id
        ).delete()
        db.session.commit()
        
        try:
            with self.client as c:
                with c.session_transaction() as sess:
                    sess['_user_id'] = str(res1.user.id)
                    sess['_fresh'] = True
                
                # Check starting state has 3 remaining requests
                response = c.get('/directory/')
                self.assertEqual(response.status_code, 200)
                self.assertIn(b'REMAINING REQUESTS', response.data)
                self.assertIn(b'3', response.data)
                
                # Send first 3 requests - should succeed
                for i, target in enumerate(targets[:3]):
                    response = c.post(f'/directory/request-contact/{target.id}')
                    self.assertEqual(response.status_code, 200)
                    data = response.get_json()
                    self.assertTrue(data['success'])
                    
                    # Verify that remaining requests count decreases
                    resp_dir = c.get('/directory/')
                    self.assertEqual(resp_dir.status_code, 200)
                    expected_remaining = str(3 - (i + 1)).encode('utf-8')
                    self.assertIn(expected_remaining, resp_dir.data)
                    
                # Send the 4th request - should fail with 400 Bad Request due to limit
                fourth_target = targets[3]
                response = c.post(f'/directory/request-contact/{fourth_target.id}')
                self.assertEqual(response.status_code, 400)
                data = response.get_json()
                self.assertFalse(data['success'])
                self.assertIn('limit', data['message'].lower())
        finally:
            # Clean up requests created in this test
            ContactRequest.query.filter(
                ContactRequest.requester_id == res1.id
            ).delete()
            db.session.commit()

    def test_tower_sorting(self):
        from app.utils.helpers import sort_towers
        
        # Test sorting tuple choices
        tuples = [('1', 'T10'), ('2', 'T2'), ('3', 'T1'), ('4', 'T12'), ('5', 'T9'), ('6', 'Tower A')]
        sorted_tuples = sort_towers(tuples)
        self.assertEqual(sorted_tuples, [
            ('3', 'T1'),
            ('2', 'T2'),
            ('5', 'T9'),
            ('1', 'T10'),
            ('4', 'T12'),
            ('6', 'Tower A')
        ])

        # Test sorting dictionaries
        dicts = [{'name': 'T11'}, {'name': 'T3'}, {'name': 'T1'}, {'name': 'T2'}]
        sorted_dicts = sort_towers(dicts)
        self.assertEqual(sorted_dicts, [
            {'name': 'T1'},
            {'name': 'T2'},
            {'name': 'T3'},
            {'name': 'T11'}
        ])

if __name__ == '__main__':
    unittest.main()
