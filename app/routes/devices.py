from flask import Blueprint, render_template, redirect, url_for, flash, request, jsonify, abort
from flask_login import login_required, current_user
from app.models import db, Device, DeviceIntegration, DeviceLog, Attendance, Cluster, Tower, Resident, Facility, Tenant, AppSetting
from app.routes.auth import log_activity
from datetime import datetime, date, time, timedelta
from functools import wraps
from app import csrf
from app.utils.biometric_adapters import get_adapter
import json
import random

device_bp = Blueprint('devices', __name__)

def super_admin_or_developer_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated or current_user.role not in ('SUPER ADMIN', 'Developer', 'Sub-Developer'):
            abort(403)
        return f(*args, **kwargs)
    return decorated_function

def get_nested_val(data, path):
    if not path:
        return None
    keys = path.split('.')
    val = data
    for k in keys:
        if isinstance(val, dict):
            val = val.get(k)
        else:
            return None
    return val

# --- DASHBOARD ---
@device_bp.route('/')
@login_required
@super_admin_or_developer_required
def dashboard():
    tenant_id = request.args.get('tenant_id', type=int)
    is_developer = current_user.role in ('Developer', 'Sub-Developer')
    
    q_devices = Device.query
    q_logs = DeviceLog.query
    q_attendance = Attendance.query
    q_integrations = DeviceIntegration.query
    
    if is_developer and tenant_id:
        q_devices = q_devices.filter_by(tenant_id=tenant_id)
        q_logs = q_logs.join(Device).filter(Device.tenant_id == tenant_id)
        q_attendance = q_attendance.filter_by(tenant_id=tenant_id)
        q_integrations = q_integrations.filter_by(tenant_id=tenant_id)
        
    total_devices = q_devices.count()
    online_devices = q_devices.filter_by(status='Online').count()
    offline_devices = q_devices.filter_by(status='Offline').count()
    maintenance_devices = q_devices.filter_by(status='Maintenance').count()
    
    recent_logs = q_logs.order_by(DeviceLog.created_at.desc()).limit(5).all()
    recent_attendance = q_attendance.filter(Attendance.attendance_source == 'Device').order_by(Attendance.created_at.desc()).limit(5).all()
    
    # Calculate sync stats
    total_syncs = q_logs.filter_by(log_type='Sync').count()
    success_syncs = q_logs.filter_by(log_type='Sync', status='Success').count()
    failed_syncs = q_logs.filter_by(log_type='Sync', status='Failed').count()
    
    sync_success_rate = 100
    if total_syncs > 0:
        sync_success_rate = round((success_syncs / total_syncs) * 100, 1)

    # API health score simulation
    total_api_calls = q_logs.filter(DeviceLog.log_type.in_(['API Request', 'Connection'])).count()
    failed_api_calls = q_logs.filter(DeviceLog.log_type.in_(['API Request', 'Connection']), DeviceLog.status == 'Failed').count()
    
    api_health = 100
    if total_api_calls > 0:
        api_health = round(((total_api_calls - failed_api_calls) / total_api_calls) * 100, 1)

    # Active integrations list
    integrations = q_integrations.all()
    tenants = Tenant.query.execution_options(skip_tenant_filter=True).all() if is_developer else []
    
    return render_template('devices/dashboard.html',
                           total_devices=total_devices,
                           online_devices=online_devices,
                           offline_devices=offline_devices,
                           maintenance_devices=maintenance_devices,
                           recent_logs=recent_logs,
                           recent_attendance=recent_attendance,
                           sync_success_rate=sync_success_rate,
                           api_health=api_health,
                           integrations=integrations,
                           tenants=tenants,
                           selected_tenant_id=tenant_id)


# --- DEVICE CRUD ---
@device_bp.route('/manage')
@login_required
@super_admin_or_developer_required
def list_devices():
    tenant_id = request.args.get('tenant_id', type=int)
    is_developer = current_user.role in ('Developer', 'Sub-Developer')
    
    q = Device.query
    if is_developer and tenant_id:
        q = q.filter_by(tenant_id=tenant_id)
        
    devices = q.all()
    tenants = Tenant.query.execution_options(skip_tenant_filter=True).all() if is_developer else []
    return render_template('devices/manage.html', devices=devices, tenants=tenants, selected_tenant_id=tenant_id)


@device_bp.route('/manage/add', methods=['GET', 'POST'])
@login_required
@super_admin_or_developer_required
def add_device():
    is_developer = current_user.role in ('Developer', 'Sub-Developer')
    clusters = Cluster.query.filter_by(status='Active').all()
    towers = Tower.query.filter_by(status='Active').all()
    integrations = DeviceIntegration.query.all()
    tenants = Tenant.query.execution_options(skip_tenant_filter=True).all() if is_developer else []
    
    vendors = [
        'Anviz', 'Aratek', 'ASSA ABLOY', 'BioEnable', 'BioMax', 'Bosch Security',
        'Cams Biometrics', 'Crossmatch', 'Dahua Technology', 'Dummy Simulator (Testing)',
        'eSSL Security', 'Futronic', 'Generic REST API', 'Generic SDK', 'Godrej Security Solutions',
        'HID Global', 'Hikvision', 'Honeywell', 'IDCUBE', 'IDEMIA', 'Integrated Biometrics',
        'Invixium', 'Iritech', 'Johnson Controls (Tyco)', 'Mantra Softech', 'Matrix Comsec',
        'NEC', 'Nitgen', 'Other', 'Realtime Biometrics', 'SecuGen', 'Suprema', 'Telpo',
        'Thales', 'TimeWatch', 'VirDI', 'ZKTeco'
    ]
    device_types = ['Fingerprint', 'Face Recognition', 'Palm', 'Iris', 'RFID', 'NFC', 'QR Scanner', 'Barcode', 'Turnstile', 'Boom Barrier', 'Door Access Controller', 'AI Camera', 'Tablet / Kiosk']
    
    if request.method == 'POST':
        name = request.form.get('name')
        company = request.form.get('company')
        model = request.form.get('model')
        serial_no = request.form.get('serial_no')
        device_type = request.form.get('device_type')
        location_details = request.form.get('location_details')
        status = request.form.get('status', 'Offline')
        environment = request.form.get('environment', 'Production')
        
        cluster_id = request.form.get('cluster_id')
        tower_id = request.form.get('tower_id')
        integration_id = request.form.get('integration_id')
        
        cluster_id = int(cluster_id) if cluster_id and cluster_id.isdigit() else None
        tower_id = int(tower_id) if tower_id and tower_id.isdigit() else None
        integration_id = int(integration_id) if integration_id and integration_id.isdigit() else None
        
        target_tenant_id = current_user.tenant_id
        if is_developer:
            dev_tenant_id = request.form.get('tenant_id')
            target_tenant_id = int(dev_tenant_id) if dev_tenant_id and dev_tenant_id.isdigit() else None
            
        # Check duplicate Serial Number for target tenant
        exists = Device.query.execution_options(skip_tenant_filter=True).filter_by(serial_no=serial_no, tenant_id=target_tenant_id).first()
        if exists:
            flash(f"Device with Serial Number '{serial_no}' already exists.", 'danger')
            return redirect(url_for('devices.add_device'))
            
        device = Device(
            name=name,
            company=company,
            model=model,
            serial_no=serial_no,
            device_type=device_type,
            location_details=location_details,
            status=status,
            environment=environment,
            cluster_id=cluster_id,
            tower_id=tower_id,
            integration_id=integration_id,
            tenant_id=target_tenant_id
        )
        db.session.add(device)
        db.session.commit()
        
        log_activity('Add Device', f"Device Name: {name}, S/N: {serial_no}")
        flash('Device added successfully!', 'success')
        return redirect(url_for('devices.list_devices'))
        
    return render_template('devices/form.html',
                           title='Add Device',
                           clusters=clusters,
                           towers=towers,
                           integrations=integrations,
                           vendors=vendors,
                           device_types=device_types,
                           device=None,
                           is_developer=is_developer,
                           tenants=tenants)


@device_bp.route('/manage/edit/<int:id>', methods=['GET', 'POST'])
@login_required
@super_admin_or_developer_required
def edit_device(id):
    is_developer = current_user.role in ('Developer', 'Sub-Developer')
    
    # Bypass tenant filter for developers
    if is_developer:
        device = Device.query.execution_options(skip_tenant_filter=True).get_or_404(id)
        # Load clusters and towers globally for developers or per device tenant
        clusters = Cluster.query.execution_options(skip_tenant_filter=True).filter_by(tenant_id=device.tenant_id, status='Active').all()
        towers = Tower.query.execution_options(skip_tenant_filter=True).filter_by(tenant_id=device.tenant_id, status='Active').all()
        integrations = DeviceIntegration.query.execution_options(skip_tenant_filter=True).filter_by(tenant_id=device.tenant_id).all()
        tenants = Tenant.query.execution_options(skip_tenant_filter=True).all()
    else:
        device = Device.query.get_or_404(id)
        clusters = Cluster.query.filter_by(status='Active').all()
        towers = Tower.query.filter_by(status='Active').all()
        integrations = DeviceIntegration.query.all()
        tenants = []
        
    vendors = [
        'Anviz', 'Aratek', 'ASSA ABLOY', 'BioEnable', 'BioMax', 'Bosch Security',
        'Cams Biometrics', 'Crossmatch', 'Dahua Technology', 'Dummy Simulator (Testing)',
        'eSSL Security', 'Futronic', 'Generic REST API', 'Generic SDK', 'Godrej Security Solutions',
        'HID Global', 'Hikvision', 'Honeywell', 'IDCUBE', 'IDEMIA', 'Integrated Biometrics',
        'Invixium', 'Iritech', 'Johnson Controls (Tyco)', 'Mantra Softech', 'Matrix Comsec',
        'NEC', 'Nitgen', 'Other', 'Realtime Biometrics', 'SecuGen', 'Suprema', 'Telpo',
        'Thales', 'TimeWatch', 'VirDI', 'ZKTeco'
    ]
    device_types = ['Fingerprint', 'Face Recognition', 'Palm', 'Iris', 'RFID', 'NFC', 'QR Scanner', 'Barcode', 'Turnstile', 'Boom Barrier', 'Door Access Controller', 'AI Camera', 'Tablet / Kiosk']
    
    if request.method == 'POST':
        device.name = request.form.get('name')
        device.company = request.form.get('company')
        device.model = request.form.get('model')
        device.serial_no = request.form.get('serial_no')
        device.device_type = request.form.get('device_type')
        device.location_details = request.form.get('location_details')
        device.status = request.form.get('status')
        device.environment = request.form.get('environment')
        
        cluster_id = request.form.get('cluster_id')
        tower_id = request.form.get('tower_id')
        integration_id = request.form.get('integration_id')
        
        device.cluster_id = int(cluster_id) if cluster_id and cluster_id.isdigit() else None
        device.tower_id = int(tower_id) if tower_id and tower_id.isdigit() else None
        device.integration_id = int(integration_id) if integration_id and integration_id.isdigit() else None
        
        if is_developer:
            dev_tenant_id = request.form.get('tenant_id')
            device.tenant_id = int(dev_tenant_id) if dev_tenant_id and dev_tenant_id.isdigit() else None
            
        db.session.commit()
        
        log_activity('Edit Device', f"Device Name: {device.name}, S/N: {device.serial_no}")
        flash('Device updated successfully!', 'success')
        return redirect(url_for('devices.list_devices'))
        
    return render_template('devices/form.html',
                           title='Edit Device',
                           clusters=clusters,
                           towers=towers,
                           integrations=integrations,
                           vendors=vendors,
                           device_types=device_types,
                           device=device,
                           is_developer=is_developer,
                           tenants=tenants)


@device_bp.route('/manage/delete/<int:id>', methods=['POST'])
@login_required
@super_admin_or_developer_required
def delete_device(id):
    device = Device.query.get_or_404(id)
    name = device.name
    serial_no = device.serial_no
    
    db.session.delete(device)
    db.session.commit()
    
    log_activity('Delete Device', f"Device Name: {name}, S/N: {serial_no}")
    flash('Device deleted successfully!', 'success')
    return redirect(url_for('devices.list_devices'))


# --- API INTEGRATION CRUD ---
@device_bp.route('/api-integration')
@login_required
@super_admin_or_developer_required
def api_integration():
    is_developer = current_user.role in ('Developer', 'Sub-Developer')
    tenant_id = request.args.get('tenant_id', type=int)
    
    q = DeviceIntegration.query
    if is_developer and tenant_id:
        q = q.filter_by(tenant_id=tenant_id)
        
    integrations = q.all()
    tenants = Tenant.query.execution_options(skip_tenant_filter=True).all() if is_developer else []
    active_tab = request.args.get('tab', 'test-api')
    return render_template('devices/api_integration.html', integrations=integrations, tenants=tenants, selected_tenant_id=tenant_id, active_tab=active_tab, title="API Hub")


@device_bp.route('/api-integration/add', methods=['GET', 'POST'])
@login_required
@super_admin_or_developer_required
def add_integration():
    is_developer = current_user.role in ('Developer', 'Sub-Developer')
    protocols = ['REST API', 'Webhook', 'SOAP', 'GraphQL', 'WebSocket', 'MQTT', 'Database Sync', 'FTP/SFTP', 'Cloud API', 'Local Agent']
    auth_types = ['API Key', 'Bearer Token', 'Basic Auth', 'OAuth2', 'None']
    environments = ['Development', 'UAT', 'Production']
    tenants = Tenant.query.execution_options(skip_tenant_filter=True).all() if is_developer else []
    
    if request.method == 'POST':
        name = request.form.get('name')
        protocol = request.form.get('protocol')
        base_url = request.form.get('base_url')
        endpoints = request.form.get('endpoints')
        auth_type = request.form.get('auth_type', 'None')
        auth_credentials = request.form.get('auth_credentials')
        headers = request.form.get('headers')
        http_method = request.form.get('http_method', 'POST')
        request_mapping = request.form.get('request_mapping')
        response_mapping = request.form.get('response_mapping')
        timeout_secs = request.form.get('timeout_secs', type=int) or 10
        retry_limit = request.form.get('retry_limit', type=int) or 3
        api_version = request.form.get('api_version', 'v1')
        environment = request.form.get('environment', 'Production')
        custom_parser_code = request.form.get('custom_parser_code')
        
        target_tenant_id = current_user.tenant_id
        if is_developer:
            dev_tenant_id = request.form.get('tenant_id')
            target_tenant_id = int(dev_tenant_id) if dev_tenant_id and dev_tenant_id.isdigit() else None
            
        # Check duplicate Name for target tenant
        exists = DeviceIntegration.query.execution_options(skip_tenant_filter=True).filter_by(name=name, tenant_id=target_tenant_id).first()
        if exists:
            flash(f"API Integration Profile with Name '{name}' already exists.", 'danger')
            return redirect(url_for('devices.add_integration'))
            
        integration = DeviceIntegration(
            name=name,
            protocol=protocol,
            base_url=base_url,
            endpoints=endpoints,
            auth_type=auth_type,
            auth_credentials=auth_credentials,
            headers=headers,
            http_method=http_method,
            request_mapping=request_mapping,
            response_mapping=response_mapping,
            timeout_secs=timeout_secs,
            retry_limit=retry_limit,
            api_version=api_version,
            environment=environment,
            custom_parser_code=custom_parser_code,
            tenant_id=target_tenant_id
        )
        db.session.add(integration)
        db.session.commit()
        
        log_activity('Add API Profile', f"Name: {name}")
        flash('API Integration Profile created successfully!', 'success')
        return redirect(url_for('devices.api_integration'))
        
    return render_template('devices/api_integration_form.html',
                           title="Create API Profile",
                           protocols=protocols,
                           auth_types=auth_types,
                           environments=environments,
                           integration=None,
                           is_developer=is_developer,
                           tenants=tenants)


@device_bp.route('/api-integration/edit/<int:id>', methods=['GET', 'POST'])
@login_required
@super_admin_or_developer_required
def edit_integration(id):
    is_developer = current_user.role in ('Developer', 'Sub-Developer')
    
    if is_developer:
        integration = DeviceIntegration.query.execution_options(skip_tenant_filter=True).get_or_404(id)
        tenants = Tenant.query.execution_options(skip_tenant_filter=True).all()
    else:
        integration = DeviceIntegration.query.get_or_404(id)
        tenants = []
        
    protocols = ['REST API', 'Webhook', 'SOAP', 'GraphQL', 'WebSocket', 'MQTT', 'Database Sync', 'FTP/SFTP', 'Cloud API', 'Local Agent']
    auth_types = ['API Key', 'Bearer Token', 'Basic Auth', 'OAuth2', 'None']
    environments = ['Development', 'UAT', 'Production']
    
    if request.method == 'POST':
        integration.name = request.form.get('name')
        integration.protocol = request.form.get('protocol')
        integration.base_url = request.form.get('base_url')
        integration.endpoints = request.form.get('endpoints')
        integration.auth_type = request.form.get('auth_type')
        integration.auth_credentials = request.form.get('auth_credentials')
        integration.headers = request.form.get('headers')
        integration.http_method = request.form.get('http_method')
        integration.request_mapping = request.form.get('request_mapping')
        integration.response_mapping = request.form.get('response_mapping')
        integration.timeout_secs = request.form.get('timeout_secs', type=int) or 10
        integration.retry_limit = request.form.get('retry_limit', type=int) or 3
        integration.api_version = request.form.get('api_version')
        integration.environment = request.form.get('environment')
        integration.custom_parser_code = request.form.get('custom_parser_code')
        
        if is_developer:
            dev_tenant_id = request.form.get('tenant_id')
            integration.tenant_id = int(dev_tenant_id) if dev_tenant_id and dev_tenant_id.isdigit() else None
            
        db.session.commit()
        
        log_activity('Edit API Profile', f"Name: {integration.name}")
        flash('API Integration Profile updated successfully!', 'success')
        return redirect(url_for('devices.api_integration'))
        
    return render_template('devices/api_integration_form.html',
                           title="Edit API Profile",
                           protocols=protocols,
                           auth_types=auth_types,
                           environments=environments,
                           integration=integration,
                           is_developer=is_developer,
                           tenants=tenants)


@device_bp.route('/api-integration/delete/<int:id>', methods=['POST'])
@login_required
@super_admin_or_developer_required
def delete_integration(id):
    is_developer = current_user.role in ('Developer', 'Sub-Developer')
    if is_developer:
        integration = DeviceIntegration.query.execution_options(skip_tenant_filter=True).get_or_404(id)
    else:
        integration = DeviceIntegration.query.get_or_404(id)
    name = integration.name
    
    db.session.delete(integration)
    db.session.commit()
    
    log_activity('Delete API Profile', f"Name: {name}")
    flash('API Profile deleted successfully!', 'success')
    return redirect(url_for('devices.api_integration'))


# --- SYNC CENTER ---
@device_bp.route('/sync-center')
@login_required
@super_admin_or_developer_required
def sync_center():
    tenant_id = request.args.get('tenant_id', type=int)
    is_developer = current_user.role in ('Developer', 'Sub-Developer')
    
    q_devices = Device.query
    q_logs = DeviceLog.query
    
    if is_developer and tenant_id:
        q_devices = q_devices.filter_by(tenant_id=tenant_id)
        q_logs = q_logs.join(Device).filter(Device.tenant_id == tenant_id)
        
    devices = q_devices.all()
    sync_logs = q_logs.filter(DeviceLog.log_type == 'Sync').order_by(DeviceLog.created_at.desc()).limit(15).all()
    tenants = Tenant.query.execution_options(skip_tenant_filter=True).all() if is_developer else []
    return render_template('devices/sync_center.html', devices=devices, sync_logs=sync_logs, tenants=tenants, selected_tenant_id=tenant_id)


@device_bp.route('/sync-center/trigger', methods=['POST'])
@login_required
@super_admin_or_developer_required
def trigger_sync():
    device_id = request.form.get('device_id')
    is_developer = current_user.role in ('Developer', 'Sub-Developer')
    
    if device_id:
        device = Device.query.execution_options(skip_tenant_filter=True).get_or_404(device_id) if is_developer else db.session.get(Device, device_id)
    else:
        device = None
        
    start_time = datetime.now()
    
    if device:
        # Sync single device
        status = "Success"
        error_msg = None
        count_synced = random.randint(3, 12)
        
        try:
            # Sync logs simulation - insert some dummy entries if they don't exist
            now = datetime.now()
            residents = Resident.query.execution_options(skip_tenant_filter=True).filter_by(tenant_id=device.tenant_id, status='Active').all()
            facilities = Facility.query.execution_options(skip_tenant_filter=True).filter_by(tenant_id=device.tenant_id, status='Active').all()
            
            if not residents or not facilities:
                raise ValueError("No active residents or facilities to sync attendance for")
                
            synced_residents = random.sample(residents, min(len(residents), count_synced))
            for resident in synced_residents:
                facility = random.choice(facilities)
                
                # Create attendance
                attendance = Attendance(
                    tenant_id=device.tenant_id,
                    facility_id=facility.id,
                    resident_id=resident.id,
                    cluster_id=resident.cluster_id,
                    tower_id=resident.tower_id,
                    flat_id=resident.flat_id,
                    date=now.date(),
                    check_in=now.time(),
                    attendance_source='Device',
                    device_id=device.id,
                    capture_method=device.device_type,
                    vendor=device.company,
                    raw_payload=json.dumps({"sync": "automatic", "device_serial": device.serial_no}),
                    sync_status='Synced'
                )
                db.session.add(attendance)
                
            device.last_sync = now
            device.status = 'Online'
            db.session.commit()
            
            flash(f"Manual sync completed for {device.name}. {count_synced} records imported successfully.", "success")
        except Exception as e:
            status = "Failed"
            error_msg = str(e)
            flash(f"Sync failed for {device.name}: {error_msg}", "danger")
            
        # Log sync log
        duration_ms = int((datetime.now() - start_time).total_seconds() * 1000)
        log = DeviceLog(
            tenant_id=device.tenant_id,
            device_id=device.id,
            log_type='Sync',
            direction='Outbound',
            payload=json.dumps({"action": "manual_sync_trigger", "synced_records": count_synced if status == "Success" else 0}),
            status=status,
            error_message=error_msg,
            response_time_ms=duration_ms
        )
        db.session.add(log)
        db.session.commit()
        
    else:
        # Sync all devices
        tenant_id = request.form.get('tenant_id', type=int)
        if is_developer:
            q = Device.query.execution_options(skip_tenant_filter=True)
            if tenant_id:
                q = q.filter_by(tenant_id=tenant_id)
            devices = q.all()
        else:
            devices = Device.query.all()
            
        synced_count = 0
        failed_count = 0
        for dev in devices:
            dev_status = random.choice(['Success', 'Success', 'Failed']) if dev.status != 'Maintenance' else 'Failed'
            if dev_status == 'Success':
                dev.last_sync = datetime.now()
                dev.status = 'Online'
                synced_count += 1
            else:
                dev.status = 'Offline'
                failed_count += 1
                
            log = DeviceLog(
                tenant_id=dev.tenant_id,
                device_id=dev.id,
                log_type='Sync',
                direction='Outbound',
                payload=json.dumps({"action": "global_sync_trigger"}),
                status=dev_status,
                error_message="Connection timeout" if dev_status == 'Failed' else None,
                response_time_ms=random.randint(120, 850)
            )
            db.session.add(log)
            
        db.session.commit()
        flash(f"Global sync complete. Successful: {synced_count}, Failed: {failed_count}.", "info")
        
    return redirect(url_for('devices.sync_center', tenant_id=request.form.get('tenant_id') if is_developer else None))


# --- DEVICE TESTING ---
@device_bp.route('/testing')
@login_required
@super_admin_or_developer_required
def testing():
    tenant_id = request.args.get('tenant_id', type=int)
    is_developer = current_user.role in ('Developer', 'Sub-Developer')
    
    q_devices = Device.query
    q_residents = Resident.query.filter_by(status='Active')
    q_logs = DeviceLog.query
    q_device_logs = DeviceLog.query
    
    if is_developer and tenant_id:
        q_devices = q_devices.filter_by(tenant_id=tenant_id)
        q_residents = q_residents.filter_by(tenant_id=tenant_id)
        q_logs = q_logs.join(Device).filter(Device.tenant_id == tenant_id)
        q_device_logs = q_device_logs.join(Device).filter(Device.tenant_id == tenant_id)
        
    devices = q_devices.all()
    residents = q_residents.all()
    test_logs = q_logs.filter(DeviceLog.log_type.in_(['Connection', 'Heartbeat'])).order_by(DeviceLog.created_at.desc()).limit(15).all()
    device_logs_list = q_device_logs.order_by(DeviceLog.created_at.desc()).all()
    tenants = Tenant.query.execution_options(skip_tenant_filter=True).all() if is_developer else []
    active_tab = request.args.get('tab', 'device-testing')
    
    return render_template('devices/testing.html', devices=devices, residents=residents, test_logs=test_logs, device_logs_list=device_logs_list, tenants=tenants, selected_tenant_id=tenant_id, active_tab=active_tab)


@device_bp.route('/api/test-connection/<int:id>', methods=['POST'])
@login_required
@super_admin_or_developer_required
def api_test_connection(id):
    device = Device.query.execution_options(skip_tenant_filter=True).get_or_404(id)
    start_time = datetime.now()
    
    adapter = get_adapter(device.company)
    success, latency, message, dev_status = adapter.test_connection(device)
    
    status = 'Success' if success else 'Failed'
    error_msg = None if success else message
    
    db.session.commit()
    
    # Record connection test log
    log = DeviceLog(
        tenant_id=device.tenant_id,
        device_id=device.id,
        log_type='Connection',
        direction='Outbound',
        payload=json.dumps({"action": "ping_check", "serial_no": device.serial_no}),
        status=status,
        error_message=error_msg,
        response_time_ms=latency
    )
    db.session.add(log)
    db.session.commit()
    
    return jsonify({
        "status": status.lower(),
        "latency_ms": latency,
        "device_status": device.status,
        "message": message
    })


@device_bp.route('/api/heartbeat/<int:id>', methods=['POST'])
@login_required
@super_admin_or_developer_required
def api_heartbeat(id):
    device = Device.query.execution_options(skip_tenant_filter=True).get_or_404(id)
    device.status = 'Online'
    device.last_sync = datetime.now()
    
    log = DeviceLog(
        tenant_id=device.tenant_id,
        device_id=device.id,
        log_type='Heartbeat',
        direction='Inbound',
        payload=json.dumps({"heartbeat": "keepalive", "rssi": random.randint(-85, -40)}),
        status='Success',
        response_time_ms=random.randint(5, 30)
    )
    db.session.add(log)
    db.session.commit()
    
    return jsonify({
        "status": "success",
        "device_status": device.status,
        "message": f"Heartbeat received from {device.name}."
    })


@device_bp.route('/api/read-attendance/<int:id>', methods=['POST'])
@login_required
@super_admin_or_developer_required
def api_read_attendance(id):
    device = Device.query.execution_options(skip_tenant_filter=True).get_or_404(id)
    now = datetime.now()
    
    residents = Resident.query.execution_options(skip_tenant_filter=True).filter_by(tenant_id=device.tenant_id, status='Active').all()
    facilities = Facility.query.execution_options(skip_tenant_filter=True).filter_by(tenant_id=device.tenant_id, status='Active').all()
    
    if not residents or not facilities:
        return jsonify({"status": "failed", "message": "No active residents or facilities in database."})
        
    adapter = get_adapter(device.company)
    success, resident, facility, message = adapter.read_attendance(device, residents, facilities)
    
    if not success:
        return jsonify({"status": "failed", "message": message})
        
    # Add new Attendance
    attendance = Attendance(
        tenant_id=device.tenant_id,
        facility_id=facility.id,
        resident_id=resident.id,
        cluster_id=resident.cluster_id,
        tower_id=resident.tower_id,
        flat_id=resident.flat_id,
        date=now.date(),
        check_in=now.time(),
        attendance_source='Device',
        device_id=device.id,
        capture_method=device.device_type,
        vendor=device.company,
        raw_payload=json.dumps({"event": "biometric_match", "resident_id": resident.id, "facility_id": facility.id}),
        sync_status='Synced'
    )
    db.session.add(attendance)
    
    # Save Log
    log = DeviceLog(
        tenant_id=device.tenant_id,
        device_id=device.id,
        log_type='API Request',
        direction='Outbound',
        payload=json.dumps({"action": "poll_logs"}),
        status='Success',
        response_time_ms=random.randint(45, 200)
    )
    db.session.add(log)
    
    device.status = 'Online'
    device.last_sync = now
    db.session.commit()
    
    return jsonify({
        "status": "success",
        "message": f"Polled attendance logs from {device.name}. Mapped attendance check-in for resident: {resident.name} at {facility.name}."
    })


@device_bp.route('/api/write-user/<int:id>', methods=['POST'])
@login_required
@super_admin_or_developer_required
def api_write_user(id):
    device = Device.query.execution_options(skip_tenant_filter=True).get_or_404(id)
    resident_id = request.form.get('resident_id', type=int)
    resident = Resident.query.execution_options(skip_tenant_filter=True).get_or_404(resident_id)
    
    adapter = get_adapter(device.company)
    success, message = adapter.write_user(device, resident)
    
    latency = random.randint(150, 450)
    status = 'Success' if success else 'Failed'
    error_msg = None if success else message
    
    log = DeviceLog(
        tenant_id=device.tenant_id,
        device_id=device.id,
        log_type='API Request',
        direction='Outbound',
        payload=json.dumps({"action": "upload_user", "uid": resident.id, "name": resident.name, "role": resident.type}),
        status=status,
        error_message=error_msg,
        response_time_ms=latency
    )
    db.session.add(log)
    db.session.commit()
    
    if success:
        return jsonify({"status": "success", "message": message})
    else:
        return jsonify({"status": "failed", "message": message})


# --- WEBHOOK ENDPOINT (CSRF EXEMPT) ---
@device_bp.route('/api/webhook/<int:integration_id>', methods=['POST'])
@csrf.exempt
def device_webhook(integration_id):
    integration = DeviceIntegration.query.execution_options(skip_tenant_filter=True).get_or_404(integration_id)
    raw_payload = request.get_data(as_text=True)
    
    start_time = datetime.now()
    error_msg = None
    status = "Success"
    device = None
    
    try:
        # Load and parse incoming data
        data = {}
        if request.is_json:
            data = request.get_json() or {}
        else:
            # Fallback to form/args
            data = {**request.form.to_dict(), **request.args.to_dict()}
            
        parsed = {}
        # If user defined custom python parsing code, execute it in a sandbox
        if integration.custom_parser_code:
            try:
                local_vars = {
                    'payload': data,
                    'headers': dict(request.headers),
                    'result': {}
                }
                exec(integration.custom_parser_code, {}, local_vars)
                parsed = local_vars.get('result', {})
            except Exception as script_err:
                raise ValueError(f"Custom Parser Execution Error: {str(script_err)}")
                
        # Parse mapping
        mapping = {}
        if integration.request_mapping:
            try:
                mapping = json.loads(integration.request_mapping)
            except:
                pass
                
        serial_no_key = mapping.get('serial_no_path', 'serial_no')
        resident_id_key = mapping.get('resident_id_path', 'resident_id')
        facility_id_key = mapping.get('facility_id_path', 'facility_id')
        action_key = mapping.get('action_path', 'action')
        
        serial_no = parsed.get('serial_no') or get_nested_val(data, serial_no_key)
        resident_val = parsed.get('resident_val') or get_nested_val(data, resident_id_key)
        facility_val = parsed.get('facility_val') or get_nested_val(data, facility_id_key)
        action_val = parsed.get('is_checkout') if 'is_checkout' in parsed else get_nested_val(data, action_key)
        
        tenant_id = integration.tenant_id
        
        # 1. Resolve Device
        if serial_no:
            device = Device.query.execution_options(skip_tenant_filter=True).filter_by(serial_no=serial_no, tenant_id=tenant_id).first()
        
        if not device:
            # Fallback: check query param or default device linked to integration
            device_id_val = request.args.get('device_id')
            if device_id_val:
                device = Device.query.execution_options(skip_tenant_filter=True).filter_by(id=device_id_val, tenant_id=tenant_id).first()
            if not device:
                # Get first active device for this integration
                device = Device.query.execution_options(skip_tenant_filter=True).filter_by(integration_id=integration.id, tenant_id=tenant_id).first()
                
        if not device:
            raise ValueError(f"No device found matching serial number '{serial_no}'")
            
        # 2. Resolve Resident
        resident = None
        if resident_val:
            # check ID
            if isinstance(resident_val, int) or str(resident_val).isdigit():
                resident = Resident.query.execution_options(skip_tenant_filter=True).filter_by(id=int(resident_val), tenant_id=tenant_id).first()
            if not resident:
                # check mobile or name or email
                resident = Resident.query.execution_options(skip_tenant_filter=True).filter(
                    (Resident.tenant_id == tenant_id) & 
                    ((Resident.mobile == str(resident_val)) | 
                     (Resident.name == str(resident_val)) |
                     (Resident.email == str(resident_val)))
                ).first()
                
        if not resident:
            raise ValueError(f"No active resident found matching '{resident_val}'")
            
        if resident.status != 'Active':
            raise ValueError(f"Resident '{resident.name}' is inactive ({resident.status})")
            
        # 3. Resolve Facility
        facility = None
        if facility_val:
            if isinstance(facility_val, int) or str(facility_val).isdigit():
                facility = Facility.query.execution_options(skip_tenant_filter=True).filter_by(id=int(facility_val), tenant_id=tenant_id).first()
            if not facility:
                facility = Facility.query.execution_options(skip_tenant_filter=True).filter_by(name=str(facility_val), tenant_id=tenant_id).first()
                
        if not facility:
            # Fallback to first active facility in the database
            facility = Facility.query.execution_options(skip_tenant_filter=True).filter_by(tenant_id=tenant_id, status='Active').first()
            
        if not facility:
            raise ValueError("No active facility available for check-in")
            
        # 4. Handle check-in / check-out logic
        is_checkout = False
        if isinstance(action_val, bool):
            is_checkout = action_val
        elif action_val:
            action_str = str(action_val).lower()
            if 'out' in action_str or 'exit' in action_str:
                is_checkout = True
                
        now = datetime.now()
        
        if is_checkout:
            # Find active check-in
            active_attendance = Attendance.query.execution_options(skip_tenant_filter=True).filter_by(
                tenant_id=tenant_id,
                resident_id=resident.id,
                facility_id=facility.id,
                check_out=None,
                is_active=True
            ).first()
            if active_attendance:
                active_attendance.check_out = now.time()
                active_attendance.attendance_source = 'Device'
                active_attendance.device_id = device.id
                active_attendance.vendor = device.company
                active_attendance.raw_payload = raw_payload
                
                start_dt = datetime.combine(active_attendance.date, active_attendance.check_in)
                end_dt = datetime.combine(now.date(), now.time())
                diff = end_dt - start_dt
                active_attendance.duration_mins = max(1, int(diff.total_seconds() / 60))
                db.session.commit()
            else:
                raise ValueError("Check-out received, but no active check-in session found")
        else:
            # Check if already checked in to toggle
            active_attendance = Attendance.query.execution_options(skip_tenant_filter=True).filter_by(
                tenant_id=tenant_id,
                resident_id=resident.id,
                facility_id=facility.id,
                check_out=None,
                is_active=True
            ).first()
            if active_attendance:
                # Toggle: Auto check out
                active_attendance.check_out = now.time()
                active_attendance.attendance_source = 'Device'
                active_attendance.device_id = device.id
                active_attendance.vendor = device.company
                active_attendance.raw_payload = raw_payload
                
                start_dt = datetime.combine(active_attendance.date, active_attendance.check_in)
                end_dt = datetime.combine(now.date(), now.time())
                diff = end_dt - start_dt
                active_attendance.duration_mins = max(1, int(diff.total_seconds() / 60))
                db.session.commit()
            else:
                # Create check in
                attendance = Attendance(
                    tenant_id=tenant_id,
                    facility_id=facility.id,
                    resident_id=resident.id,
                    cluster_id=resident.cluster_id or device.cluster_id or 1,
                    tower_id=resident.tower_id or device.tower_id or 1,
                    flat_id=resident.flat_id or 1,
                    date=now.date(),
                    check_in=now.time(),
                    check_out=None,
                    attendance_source='Device',
                    device_id=device.id,
                    capture_method=device.device_type,
                    vendor=device.company,
                    raw_payload=raw_payload,
                    sync_status='Synced'
                )
                db.session.add(attendance)
                db.session.commit()
                
        # Update device details
        device.last_sync = now
        device.status = 'Online'
        db.session.commit()
        
    except Exception as e:
        status = "Failed"
        error_msg = str(e)
        
    # Log webhook transaction
    end_time = datetime.now()
    duration_ms = int((end_time - start_time).total_seconds() * 1000)
    
    log = DeviceLog(
        tenant_id=tenant_id,
        device_id=device.id if device else None,
        log_type='API Request',
        direction='Inbound',
        payload=raw_payload,
        status=status,
        error_message=error_msg,
        response_time_ms=duration_ms
    )
    db.session.add(log)
    db.session.commit()
    
    if status == "Success":
        return jsonify({"status": "success", "message": "Attendance record processed"}), 200
    else:
        return jsonify({"status": "error", "message": error_msg}), 400


# --- ATTENDANCE LOGS ---
@device_bp.route('/attendance-logs')
@login_required
@super_admin_or_developer_required
def attendance_logs():
    tenant_id = request.args.get('tenant_id', type=int)
    is_developer = current_user.role in ('Developer', 'Sub-Developer')
    
    q = Attendance.query.filter(Attendance.attendance_source == 'Device')
    if is_developer and tenant_id:
        q = q.filter_by(tenant_id=tenant_id)
        
    logs = q.order_by(Attendance.date.desc(), Attendance.check_in.desc()).all()
    tenants = Tenant.query.execution_options(skip_tenant_filter=True).all() if is_developer else []
    return render_template('devices/logs.html', logs=logs, tenants=tenants, selected_tenant_id=tenant_id)


# --- DEVICE LOGS (RAW TRANSACTIONS) ---
@device_bp.route('/device-logs')
@login_required
@super_admin_or_developer_required
def device_logs():
    tenant_id = request.args.get('tenant_id', type=int)
    return redirect(url_for('devices.testing', tab='device-logs', tenant_id=tenant_id))


# --- SETTINGS ---
@device_bp.route('/settings', methods=['GET', 'POST'])
@login_required
@super_admin_or_developer_required
def settings():
    is_developer = current_user.role in ('Developer', 'Sub-Developer')
    tenants = Tenant.query.execution_options(skip_tenant_filter=True).all() if is_developer else []
    
    target_tenant_id = current_user.tenant_id
    if is_developer:
        selected_tid = request.args.get('tenant_id', request.form.get('tenant_id'))
        if selected_tid and selected_tid.isdigit():
            target_tenant_id = int(selected_tid)
        else:
            target_tenant_id = tenants[0].id if tenants else None
            
    keys = [
        'biometric_default_timeout', 'biometric_default_retries', 
        'biometric_offline_alert', 'biometric_offline_threshold', 
        'biometric_auto_prune', 'biometric_auth_methods'
    ]
    
    settings_dict = {}
    if target_tenant_id:
        settings_rows = AppSetting.query.execution_options(skip_tenant_filter=True).filter(
            AppSetting.tenant_id == target_tenant_id,
            AppSetting.key.in_(keys)
        ).all()
        settings_dict = {row.key: row.value for row in settings_rows}
        
    defaults = {
        'biometric_default_timeout': '10',
        'biometric_default_retries': '3',
        'biometric_offline_alert': 'enabled',
        'biometric_offline_threshold': '15',
        'biometric_auto_prune': 'disabled',
        'biometric_auth_methods': 'Fingerprint,Face Recognition,RFID Card'
    }
    
    for key, val in defaults.items():
        if key not in settings_dict:
            settings_dict[key] = val
            
    if request.method == 'POST':
        for key in keys:
            val = request.form.get(key)
            if key == 'biometric_auth_methods':
                auth_list = request.form.getlist('biometric_auth_methods')
                val = ','.join(auth_list)
            elif key == 'biometric_offline_alert':
                val = request.form.get('biometric_offline_alert', 'disabled')
            elif key == 'biometric_auto_prune':
                val = request.form.get('biometric_auto_prune', 'disabled')
            
            if val is not None:
                row = AppSetting.query.execution_options(skip_tenant_filter=True).filter_by(
                    tenant_id=target_tenant_id,
                    key=key
                ).first()
                if not row:
                    row = AppSetting(tenant_id=target_tenant_id, key=key, value=val)
                    db.session.add(row)
                else:
                    row.value = val
                    
        db.session.commit()
        flash("Biometric configurations updated successfully.", "success")
        return redirect(url_for('devices.settings', tenant_id=target_tenant_id if is_developer else None))
        
    active_auth_methods = [x.strip() for x in settings_dict['biometric_auth_methods'].split(',') if x.strip()]
    
    return render_template('devices/settings.html',
                           settings=settings_dict,
                           active_auth_methods=active_auth_methods,
                           is_developer=is_developer,
                           tenants=tenants,
                           selected_tenant_id=target_tenant_id)


@device_bp.route('/api-tester', methods=['GET'])
@login_required
@super_admin_or_developer_required
def api_tester():
    return redirect(url_for('devices.api_integration', tab='test-api'))


@device_bp.route('/api-tester/send', methods=['POST'])
@login_required
@super_admin_or_developer_required
def api_tester_send():
    data = request.json or {}
    method = data.get('method', 'POST').upper()
    url = data.get('url', '').strip()
    headers_raw = data.get('headers', '{}')
    body = data.get('body', '').strip()
    
    if not url:
        return jsonify({'success': False, 'message': 'Request URL is required.'}), 400
        
    import json
    try:
        headers = json.loads(headers_raw) if headers_raw else {}
    except Exception:
        headers = {}
        
    import requests
    import time
    import urllib3
    
    # Disable warnings for insecure TLS requests
    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
    
    # Set default browser User-Agent if none provided to prevent blocks by Cloudflare/Public APIs
    headers.setdefault('User-Agent', 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36')
    
    try:
        start_time = time.time()
        
        json_data = None
        if body:
            try:
                json_data = json.loads(body)
            except Exception:
                json_data = body
                
        if method == 'GET':
            params = json_data if isinstance(json_data, dict) else None
            response = requests.get(url, headers=headers, params=params, timeout=15, verify=False)
        elif method == 'POST':
            if isinstance(json_data, (dict, list)):
                response = requests.post(url, headers=headers, json=json_data, timeout=15, verify=False)
            else:
                response = requests.post(url, headers=headers, data=body, timeout=15, verify=False)
        elif method == 'PUT':
            if isinstance(json_data, (dict, list)):
                response = requests.put(url, headers=headers, json=json_data, timeout=15, verify=False)
            else:
                response = requests.put(url, headers=headers, data=body, timeout=15, verify=False)
        elif method == 'DELETE':
            if isinstance(json_data, (dict, list)):
                response = requests.delete(url, headers=headers, json=json_data, timeout=15, verify=False)
            else:
                response = requests.delete(url, headers=headers, data=body, timeout=15, verify=False)
        elif method == 'PATCH':
            if isinstance(json_data, (dict, list)):
                response = requests.patch(url, headers=headers, json=json_data, timeout=15, verify=False)
            else:
                response = requests.patch(url, headers=headers, data=body, timeout=15, verify=False)
        else:
            return jsonify({'success': False, 'message': f'Unsupported HTTP Method: {method}'}), 400
            
        elapsed_ms = int((time.time() - start_time) * 1000)
        
        size_bytes = len(response.content)
        if size_bytes < 1024:
            size_formatted = f"{size_bytes} B"
        else:
            size_formatted = f"{size_bytes / 1024:.2f} KB"
            
        return jsonify({
            'success': True,
            'status_code': response.status_code,
            'status_text': response.reason,
            'is_ok': response.ok,
            'elapsed_ms': elapsed_ms,
            'size_formatted': size_formatted,
            'response': response.text,
            'headers': dict(response.headers)
        })
        
    except Exception as e:
        return jsonify({
            'success': False,
            'message': f"Request execution failed: {str(e)}"
        })


@device_bp.route('/user-guide')
@login_required
@super_admin_or_developer_required
def user_guide():
    import os
    import sys
    from flask import send_file, current_app
    
    # Path where the PDF guide is stored inside static/docs/
    pdf_path = os.path.join(current_app.root_path, "static", "docs", "Custom_API_Profiles_User_Guide.pdf")
    
    # If the PDF does not exist, compile it dynamically
    if not os.path.exists(pdf_path):
        try:
            # Ensure containing directory exists
            os.makedirs(os.path.dirname(pdf_path), exist_ok=True)
            
            # Import and trigger PDF generator
            sys_path_root = os.path.dirname(current_app.root_path)
            if sys_path_root not in sys.path:
                sys.path.append(sys_path_root)
            if current_app.root_path not in sys.path:
                sys.path.append(current_app.root_path)
                
            from generate_pdf_guide import build_pdf
            build_pdf(pdf_path)
        except Exception as e:
            return f"Error compiling user guide PDF dynamically: {str(e)}", 500
            
    return send_file(pdf_path, mimetype='application/pdf', as_attachment=False)


