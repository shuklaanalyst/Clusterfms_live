import os
import sys
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(project_root)
sys.path.append(os.path.join(project_root, 'database'))

import unittest
import json
from app import create_app, db
from app.models import User, Tenant, Survey, SurveyField, SurveyResponse, SurveyResponseDetail

class SurveyTestCase(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.app.config['TESTING'] = True
        self.app.config['WTF_CSRF_ENABLED'] = False
        self.client = self.app.test_client()
        self.app_context = self.app.app_context()
        self.app_context.push()

    def tearDown(self):
        db.session.rollback()
        self.app_context.pop()

    def test_unauthenticated_access(self):
        # Accessing Surveys dashboard without login should redirect (302)
        response = self.client.get('/surveys/dashboard')
        self.assertEqual(response.status_code, 302)

    def test_authenticated_dashboard(self):
        # Find a SUPER ADMIN user
        admin_user = User.query.filter_by(role='SUPER ADMIN').first()
        if not admin_user:
            self.skipTest("No SUPER ADMIN user found in database.")

        with self.client.session_transaction() as sess:
            sess['_user_id'] = str(admin_user.id)
            sess['_fresh'] = True

        response = self.client.get('/surveys/dashboard')
        self.assertEqual(response.status_code, 200)

    def test_survey_creation_and_public_submission(self):
        # Find a SUPER ADMIN user
        admin_user = User.query.filter_by(role='SUPER ADMIN').first()
        if not admin_user:
            self.skipTest("No SUPER ADMIN user found in database.")

        with self.client.session_transaction() as sess:
            sess['_user_id'] = str(admin_user.id)
            sess['_fresh'] = True

        # 1. Create a survey via POST AJAX
        payload = {
            'settings': {
                'name': 'Test Survey Created in Unit Test',
                'description': 'Description for unit test survey',
                'start_date': '',
                'end_date': '',
                'is_anonymous': False,
                'allow_multiple_responses': True,
                'thank_you_message': 'Thanks!',
                'status': 'Active'
            },
            'fields': [
                {
                    'label': 'Your Name',
                    'field_type': 'text',
                    'placeholder': 'Enter your full name',
                    'is_required': True
                },
                {
                    'label': 'Rating',
                    'field_type': 'rating',
                    'max_value': 5,
                    'is_required': False
                }
            ]
        }
        response = self.client.post(
            '/surveys/create',
            data=json.dumps(payload),
            content_type='application/json'
        )
        self.assertEqual(response.status_code, 200)
        res_data = response.get_json()
        self.assertTrue(res_data['success'])

        # 2. Query the created survey
        survey = Survey.query.filter_by(name='Test Survey Created in Unit Test').first()
        self.assertIsNotNone(survey)
        self.assertEqual(len(survey.fields), 2)
        
        # 3. Submit public response anonymously (no login needed)
        submission = {
            f'field_{survey.fields[0].id}': 'John Doe',
            f'field_{survey.fields[1].id}': '4'
        }
        
        # Logout to ensure public submission is anonymous
        with self.client.session_transaction() as sess:
            sess.clear()

        response = self.client.post(
            f'/surveys/public/{survey.token}',
            data=submission
        )
        self.assertEqual(response.status_code, 200)
        res_data = response.get_json()
        self.assertTrue(res_data['success'])
        self.assertEqual(res_data['message'], 'Thanks!')

        # 4. Check if response is recorded in database
        db_response = SurveyResponse.query.filter_by(survey_id=survey.id).first()
        self.assertIsNotNone(db_response)
        self.assertEqual(db_response.ip_address, '127.0.0.1')
        self.assertEqual(len(db_response.details), 2)
        
        # Verify details
        details_map = {d.field_id: d.value for d in db_response.details}
        self.assertEqual(details_map[survey.fields[0].id], 'John Doe')
        self.assertEqual(details_map[survey.fields[1].id], '4')

if __name__ == '__main__':
    unittest.main()
