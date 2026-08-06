import os
import sys
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(project_root)
sys.path.append(os.path.join(project_root, 'database'))

import os, sys
sys.path.append(os.getcwd())
import unittest
from app import create_app
from app.models import db, User

class AnalyticsTestCase(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.client = self.app.test_client()
        self.app_context = self.app.app_context()
        self.app_context.push()
        
    def tearDown(self):
        db.session.rollback()
        self.app_context.pop()
        
    def test_unauthenticated_access(self):
        # Accessing endpoint without login should return 401 or redirect to login (302)
        response = self.client.get('/reports/api/analytics-data')
        self.assertIn(response.status_code, [302, 401])
        
    def test_unauthorized_access(self):
        # Find a resident user (regular user role: 'users')
        resident_user = User.query.filter_by(role='users').first()
        if not resident_user:
            self.skipTest("No regular resident user found in database.")
            
        with self.client.session_transaction() as sess:
            sess['_user_id'] = str(resident_user.id)
            sess['_fresh'] = True
            
        response = self.client.get('/reports/api/analytics-data')
        # Regular user should get 403 Forbidden
        self.assertEqual(response.status_code, 403)

    def test_authorized_access_and_json_format(self):
        # Find an admin user (role: 'SUPER ADMIN' or 'admin')
        admin_user = User.query.filter(User.role.in_(['SUPER ADMIN', 'admin'])).first()
        if not admin_user:
            self.skipTest("No admin or super admin user found in database.")
            
        with self.client.session_transaction() as sess:
            sess['_user_id'] = str(admin_user.id)
            sess['_fresh'] = True
            
        response = self.client.get('/reports/api/analytics-data')
        self.assertEqual(response.status_code, 200)
        
        data = response.get_json()
        self.assertIsNotNone(data)
        
        # Verify JSON schema/keys
        expected_keys = [
            'kpi', 'trends', 'peak_hours', 'weekday_weekend',
            'status_distribution', 'facility_performance',
            'recent_bookings', 'top_users', 'revenue_summary', 'insights'
        ]
        for key in expected_keys:
            self.assertIn(key, data)
            
        # Verify KPI structure
        kpi = data['kpi']
        kpi_keys = [
            'total_bookings', 'approved_bookings', 'pending_bookings',
            'cancelled_bookings', 'today_bookings', 'upcoming_bookings',
            'completed_bookings', 'total_revenue', 'deposits_collected',
            'pending_deposits', 'avg_booking_value', 'total_facilities',
            'active_facilities', 'active_members', 'new_members',
            'most_booked_facility', 'least_booked_facility', 'utilization_rate'
        ]
        for key in kpi_keys:
            self.assertIn(key, kpi)
            
        # Check type correctness
        self.assertIsInstance(kpi['total_bookings'], int)
        self.assertIsInstance(kpi['total_revenue'], (int, float))
        self.assertIsInstance(kpi['deposits_collected'], (int, float))
        self.assertIsInstance(kpi['utilization_rate'], (int, float))
        
        # Verify insights
        insights = data['insights']
        self.assertIn('highest_revenue_facility', insights)
        self.assertIn('lowest_utilization_facility', insights)
        self.assertIn('highest_booking_day', insights)

if __name__ == '__main__':
    unittest.main()
