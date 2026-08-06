import os
import sys
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(project_root)
sys.path.append(os.path.join(project_root, 'database'))

import os
import sys
sys.path.append(os.getcwd())
import unittest
import json
from app import create_app
from app.models import db, User, Device, DeviceIntegration, DeviceLog, Attendance, Resident, Facility

class DevicesTestCase(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.app.config['TESTING'] = True
        self.app.config['WTF_CSRF_ENABLED'] = False
        self.client = self.app.test_client()
        self.app_context = self.app.app_context()
        self.app_context.push()
        self.cleanup_test_data()
        
    def tearDown(self):
        self.cleanup_test_data()
        db.session.rollback()
        self.app_context.pop()

    def cleanup_test_data(self):
        try:
            # Clean up test logs and attendances
            DeviceLog.query.filter(
                (DeviceLog.payload.like('%TEST%')) | 
                (DeviceLog.payload.like('%webhook%')) | 
                (DeviceLog.payload.like('%ping%'))
            ).delete()
            
            Attendance.query.filter(
                (Attendance.raw_payload.like('%TEST%')) | 
                (Attendance.raw_payload.like('%webhook%'))
            ).delete()
            
            # Clean up test devices
            Device.query.filter(Device.serial_no.in_(['HIK-TEST-998127', 'ZK-TEST-WEBHOOK-55', 'HIK-PING-12345'])).delete()
            
            # Clean up test integrations
            DeviceIntegration.query.filter(DeviceIntegration.name.in_(['Test Hikvision Integration', 'ZKTeco Webhook Profile'])).delete()
            
            db.session.commit()
        except Exception as e:
            db.session.rollback()
        
    def test_unauthenticated_access(self):
        # Test unauthenticated redirects to login (302)
        response = self.client.get('/devices/')
        self.assertEqual(response.status_code, 302)
        
    def test_regular_user_forbidden(self):
        # Test regular user (role='users') is forbidden (403)
        regular_user = User.query.filter_by(role='users').first()
        if not regular_user:
            self.skipTest("No regular resident user found in database.")
            
        with self.client.session_transaction() as sess:
            sess['_user_id'] = str(regular_user.id)
            sess['_fresh'] = True
            
        response = self.client.get('/devices/')
        self.assertEqual(response.status_code, 403)
        
        response = self.client.get('/devices/manage')
        self.assertEqual(response.status_code, 403)
        
        response = self.client.get('/devices/api-integration')
        self.assertEqual(response.status_code, 403)
        
    def test_super_admin_allowed(self):
        # Test SUPER ADMIN user has access (200)
        super_admin = User.query.filter_by(role='SUPER ADMIN').first()
        if not super_admin:
            self.skipTest("No SUPER ADMIN user found in database.")
            
        with self.client.session_transaction() as sess:
            sess['_user_id'] = str(super_admin.id)
            sess['_fresh'] = True
            
        response = self.client.get('/devices/')
        self.assertEqual(response.status_code, 200)
        
        response = self.client.get('/devices/manage')
        self.assertEqual(response.status_code, 200)

    def test_device_crud_operations(self):
        super_admin = User.query.filter_by(role='SUPER ADMIN').first()
        if not super_admin:
            self.skipTest("No SUPER ADMIN user found in database.")
            
        with self.client.session_transaction() as sess:
            sess['_user_id'] = str(super_admin.id)
            sess['_fresh'] = True
            
        # Create a test API integration first
        integration = DeviceIntegration(
            name="Test Hikvision Integration",
            protocol="REST API",
            base_url="http://localhost:9000",
            environment="Production"
        )
        db.session.add(integration)
        db.session.commit()
        
        # Test adding a Device
        response = self.client.post('/devices/manage/add', data={
            'name': 'Test Main Entry Gate',
            'company': 'Hikvision',
            'model': 'DS-K1T671M',
            'serial_no': 'HIK-TEST-998127',
            'device_type': 'Face Recognition',
            'location_details': 'Lobby A Entrance',
            'status': 'Online',
            'environment': 'Production',
            'integration_id': str(integration.id)
        }, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        
        # Verify in DB
        device = Device.query.filter_by(serial_no='HIK-TEST-998127').first()
        self.assertIsNotNone(device)
        self.assertEqual(device.name, 'Test Main Entry Gate')
        self.assertEqual(device.integration_id, integration.id)
        
        # Test editing a Device
        response = self.client.post(f'/devices/manage/edit/{device.id}', data={
            'name': 'Updated Main Entry Gate',
            'company': 'Hikvision',
            'model': 'DS-K1T671M-UPDATED',
            'serial_no': 'HIK-TEST-998127',
            'device_type': 'Face Recognition',
            'location_details': 'Lobby A Entrance Updated',
            'status': 'Maintenance',
            'environment': 'Production',
            'integration_id': str(integration.id)
        }, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        
        # Verify edit
        db.session.refresh(device)
        self.assertEqual(device.name, 'Updated Main Entry Gate')
        self.assertEqual(device.status, 'Maintenance')
        
        # Test deleting a Device
        device_id = device.id
        response = self.client.post(f'/devices/manage/delete/{device_id}', follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        
        # Verify deletion
        deleted_device = db.session.get(Device, device_id)
        self.assertIsNone(deleted_device)

    def test_webhook_mapping_parsing(self):
        # 1. Create mapping profile
        mapping_data = {
            "serial_no_path": "serial_number",
            "resident_id_path": "resident_uid",
            "facility_id_path": "facility_id",
            "action_path": "action"
        }
        
        integration = DeviceIntegration(
            name="ZKTeco Webhook Profile",
            protocol="Webhook",
            request_mapping=json.dumps(mapping_data),
            environment="Production"
        )
        db.session.add(integration)
        db.session.commit()
        
        # 2. Add device mapping that serial number
        device = Device(
            name="Gate Turnstile X",
            company="ZKTeco",
            serial_no="ZK-TEST-WEBHOOK-55",
            device_type="RFID",
            status="Online",
            integration_id=integration.id
        )
        db.session.add(device)
        
        # Find active resident and facility
        resident = Resident.query.filter_by(status='Active').first()
        facility = Facility.query.filter_by(status='Active').first()
        if not resident or not facility:
            self.skipTest("Need active resident and facility in database to test webhook mapping.")
            
        db.session.commit()
        
        # 3. Simulate POST webhook payload to receiver
        payload = {
            "serial_number": "ZK-TEST-WEBHOOK-55",
            "resident_uid": resident.id,
            "facility_id": facility.id,
            "action": "check-in"
        }
        
        # Check-in webhook call (exempt from CSRF)
        response = self.client.post(
            f'/devices/api/webhook/{integration.id}',
            data=json.dumps(payload),
            content_type='application/json'
        )
        self.assertEqual(response.status_code, 200)
        
        # Verify Attendance record was created in database
        attendance = Attendance.query.filter_by(
            resident_id=resident.id,
            facility_id=facility.id,
            attendance_source='Device',
            device_id=device.id
        ).first()
        
        self.assertIsNotNone(attendance)
        self.assertEqual(attendance.vendor, 'ZKTeco')
        self.assertIsNone(attendance.check_out) # it should be check-in, checkout is None
        
        # Verify DeviceLog record was written
        log = DeviceLog.query.filter_by(device_id=device.id, log_type='API Request').first()
        self.assertIsNotNone(log)
        self.assertEqual(log.status, 'Success')
        self.assertIn('ZK-TEST-WEBHOOK-55', log.payload)

    def test_connection_testing_simulators(self):
        super_admin = User.query.filter_by(role='SUPER ADMIN').first()
        if not super_admin:
            self.skipTest("No SUPER ADMIN user found in database.")
            
        with self.client.session_transaction() as sess:
            sess['_user_id'] = str(super_admin.id)
            sess['_fresh'] = True
            
        # Add test device
        device = Device(
            name="Ping Test Device",
            company="Hikvision",
            serial_no="HIK-PING-12345",
            device_type="AI Camera",
            status="Online"
        )
        db.session.add(device)
        db.session.commit()
        
        # Test connection ping API
        response = self.client.post(f'/devices/api/test-connection/{device.id}')
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data['status'], 'success')
        self.assertIn('latency_ms', data)
        
        # Test heartbeat ping API
        response = self.client.post(f'/devices/api/heartbeat/{device.id}')
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data['status'], 'success')

    def test_custom_python_parser_webhook(self):
        # 1. Create mapping profile with custom parser code
        custom_code = (
            "result['serial_no'] = payload.get('sn')\n"
            "result['resident_val'] = payload.get('uid')\n"
            "result['facility_val'] = payload.get('zone')\n"
            "result['is_checkout'] = payload.get('dir') == 'out'\n"
        )
        
        integration = DeviceIntegration(
            name="ZKTeco Webhook Profile",
            protocol="Webhook",
            custom_parser_code=custom_code,
            environment="Production"
        )
        db.session.add(integration)
        db.session.commit()
        
        # 2. Add device mapping that serial number
        device = Device(
            name="Gate Turnstile X",
            company="ZKTeco",
            serial_no="ZK-TEST-WEBHOOK-55",
            device_type="RFID",
            status="Online",
            integration_id=integration.id
        )
        db.session.add(device)
        
        # Find active resident and facility
        resident = Resident.query.filter_by(status='Active').first()
        facility = Facility.query.filter_by(status='Active').first()
        if not resident or not facility:
            self.skipTest("Need active resident and facility in database to test webhook custom parser.")
            
        db.session.commit()
        
        # 3. Simulate POST webhook payload to receiver
        payload = {
            "sn": "ZK-TEST-WEBHOOK-55",
            "uid": resident.id,
            "zone": facility.id,
            "dir": "in"
        }
        
        # Check-in webhook call (exempt from CSRF)
        response = self.client.post(
            f'/devices/api/webhook/{integration.id}',
            data=json.dumps(payload),
            content_type='application/json'
        )
        self.assertEqual(response.status_code, 200)
        
        # Verify Attendance record was created in database
        attendance = Attendance.query.filter_by(
            resident_id=resident.id,
            facility_id=facility.id,
            attendance_source='Device',
            device_id=device.id
        ).first()
        
        self.assertIsNotNone(attendance)
        self.assertEqual(attendance.vendor, 'ZKTeco')
        self.assertIsNone(attendance.check_out)

if __name__ == '__main__':
    unittest.main()
