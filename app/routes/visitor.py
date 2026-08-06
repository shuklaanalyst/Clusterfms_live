from flask import Blueprint, render_template, redirect, url_for, flash, request, abort, jsonify, current_app
from flask_login import login_required, current_user
from app import csrf
from app.models import (db, User, Resident, Flat, Tower, Cluster, Visitor, VisitorEntry,
                        VisitorExit, VisitorApproval, VisitorPhoto, VisitorNotification,
                        VisitorAudit, VisitorBlacklist, VisitorQRPass, VisitorOTPPass, VisitorSetting,
                        ParkingSlot, ParkingTransaction)
from app.routes.auth import log_activity
from app.utils.helpers import validate_indian_vehicle_number
from datetime import datetime, UTC, date, time, timedelta
from sqlalchemy import func, or_, and_, desc
from functools import wraps
import json
import os
import uuid
import csv
import io
from itsdangerous import URLSafeSerializer, BadSignature

PASS_TYPE_MAPPING = {
    'One Time': 'One-Time Entry',
    'Frequent': 'Frequent Visitor',
    'Multiple': 'Multiple Entries',
    'Family Guest': 'Family Guest',
    'Event Guest': 'Event party guest'
}

def get_secure_pass_serializer():
    return URLSafeSerializer(current_app.config.get('SECRET_KEY', 'default-vms-secret-key'), salt='visitor-pass-secure')

def encrypt_pass_token(token):
    s = get_secure_pass_serializer()
    return s.dumps(token)

def decrypt_pass_token(secure_token):
    s = get_secure_pass_serializer()
    try:
        return s.loads(secure_token)
    except BadSignature:
        return None

def mask_name(name):
    if not name:
        return ""
    parts = name.strip().split()
    if len(parts) == 1:
        n = parts[0]
        return n[0] + "*" * (len(n) - 1) if len(n) > 1 else n
    masked = []
    for p in parts:
        if len(p) > 1:
            masked.append(p[0] + "*" * (len(p) - 1))
        else:
            masked.append(p)
    return " ".join(masked)

visitor_bp = Blueprint('visitor', __name__)

# Run migration check on first request safely within application context
@visitor_bp.before_app_request
def run_visitor_migrations_once():
    if not getattr(current_app, '_visitor_migrations_run', False):
        try:
            from sqlalchemy import inspect
            inspector = inspect(db.engine)
            columns = [c['name'] for c in inspector.get_columns('visitor_qr_passes')]
            if 'otp_code' not in columns:
                db.session.execute(db.text("ALTER TABLE visitor_qr_passes ADD COLUMN otp_code VARCHAR(6)"))
                db.session.commit()
                
            # Migrate parking_transactions slot_id column to nullable
            p_cols = inspector.get_columns('parking_transactions')
            slot_id_col = next((c for c in p_cols if c['name'] == 'slot_id'), None)
            if slot_id_col and not slot_id_col['nullable']:
                if 'mysql' in str(db.engine.url):
                    db.session.execute(db.text("ALTER TABLE parking_transactions MODIFY COLUMN slot_id INT NULL"))
                    db.session.commit()
            current_app._visitor_migrations_run = True
        except Exception as e:
            print(f"Startup migration error: {e}")

from app.modules.core.decorators import roles_required

# --- Settings Helper ---
def get_vms_setting(key, default=None):
    setting = VisitorSetting.query.filter_by(key=key).first()
    if setting:
        return setting.value
    return default

def set_vms_setting(key, value):
    setting = VisitorSetting.query.filter_by(key=key).first()
    if not setting:
        setting = VisitorSetting(key=key, value=value)
        db.session.add(setting)
    else:
        setting.value = value
    db.session.commit()

def allocate_parking_for_entry(entry, vehicle):
    if not vehicle:
        return None
    
    import re
    vehicle_clean = re.sub(r'[\s\-]', '', vehicle).strip().upper()
    if not vehicle_clean or vehicle_clean == 'NA':
        return None
    
    # 1. Check if it's a Resident vehicle
    resident_match = None
    search_pattern = f'%{vehicle_clean}%'
    possible_match = Resident.query.filter(
        Resident.status == 'Active',
        Resident.vehicle_details.like(search_pattern)
    ).first()
    if possible_match:
        for v_detail in possible_match.get_vehicle_details_list():
            if re.sub(r'[\s\-]', '', v_detail.get('number', '')).strip().upper() == vehicle_clean:
                resident_match = possible_match
                break
            
    if resident_match:
        # Resident parking allocation
        slot = ParkingSlot.query.filter_by(
            assigned_resident_id=resident_match.id,
            assigned_vehicle_number=vehicle_clean
        ).first()
        if not slot:
            slot = ParkingSlot.query.filter_by(assigned_resident_id=resident_match.id).first()
            
        if slot:
            if slot.status != 'Blocked':
                active_tx = ParkingTransaction.query.filter_by(slot_id=slot.id, status='Active').first()
                if not active_tx:
                    tx = ParkingTransaction(
                        slot_id=slot.id,
                        vehicle_number=vehicle_clean,
                        vehicle_type=slot.parking_type,
                        user_type='Resident',
                        resident_id=resident_match.id,
                        entry_time=datetime.utcnow(),
                        status='Active'
                    )
                    slot.status = 'Occupied'
                    db.session.add(tx)
                    db.session.commit()
            return slot
    else:
        # Visitor parking allocation
        slot = ParkingSlot.query.filter_by(
            parking_type='Visitor',
            status='Available'
        ).order_by(ParkingSlot.id).first()
        
        # Prevent duplicate active transaction logging for same entry
        existing_tx = ParkingTransaction.query.filter_by(
            visitor_entry_id=entry.id,
            status='Active'
        ).first()
        
        if not existing_tx:
            tx = ParkingTransaction(
                slot_id=slot.id if slot else None,
                vehicle_number=vehicle_clean,
                vehicle_type='Car',
                user_type='Visitor',
                visitor_entry_id=entry.id,
                entry_time=datetime.utcnow(),
                status='Active'
            )
            if slot:
                slot.status = 'Occupied'
            db.session.add(tx)
            db.session.commit()
            return slot
            
    return None

# --- VMS Notification Helper ---
def create_vms_notification(user_id, entry_id, event_type, message):
    try:
        # App In-app notification integration (using existing Notification table if available)
        try:
            from app.models import Notification as GlobalNotification
            notif = GlobalNotification(
                user_id=user_id,
                title=event_type,
                message=message,
                link=url_for('visitor.resident_panel')
            )
            db.session.add(notif)
        except Exception as e:
            print(f"Skipped global notification log: {e}")

        # VMS specific notification logging
        vms_notif = VisitorNotification(
            user_id=user_id,
            visitor_entry_id=entry_id,
            event_type=event_type,
            message=message,
            channel='App',
            status='Sent'
        )
        db.session.add(vms_notif)
        db.session.commit()
    except Exception as e:
        print(f"Error creating VMS notification: {e}")
        db.session.rollback()

# --- VMS Audit Helper ---
def log_vms_audit(entry_id, action, details=None):
    try:
        ip_addr = request.headers.get('X-Forwarded-For', request.remote_addr) if request else '127.0.0.1'
        browser = request.headers.get('User-Agent', 'Unknown') if request else 'Unknown'
        role = current_user.role if current_user.is_authenticated else 'System'
        
        audit = VisitorAudit(
            visitor_entry_id=entry_id,
            action=action,
            action_by_role=role,
            device='Web Browser',
            ip_address=ip_addr,
            browser=browser,
            details=details
        )
        db.session.add(audit)
        db.session.commit()
    except Exception as e:
        print(f"Error creating VMS audit log: {e}")

# --- Timezone Helper Utility (uses configured system timezone from AppSetting) ---
def get_system_timezone():
    """Returns the configured system timezone name (default: Asia/Kolkata)."""
    try:
        row = VisitorSetting.query.filter_by(key='system_timezone').first()
        if row:
            return row.value
        from app.models import AppSetting
        row2 = AppSetting.query.filter_by(key='system_timezone').first()
        return row2.value if row2 else 'Asia/Kolkata'
    except Exception:
        return 'Asia/Kolkata'

# --- VMS Auto-Approval Processor ---
import threading
_last_auto_approval_run = 0.0
_auto_approval_lock = threading.Lock()

def process_auto_approvals():
    global _last_auto_approval_run
    import time as std_time
    now = std_time.time()
    if now - _last_auto_approval_run < 15:
        return
    with _auto_approval_lock:
        now = std_time.time()
        if now - _last_auto_approval_run < 15:
            return
        _last_auto_approval_run = now
    try:
        from app.models import VisitorApproval, Resident
        cutoff = datetime.now(UTC).replace(tzinfo=None) - timedelta(minutes=5)
        timed_out = VisitorEntry.query.filter(
            VisitorEntry.status == 'Awaiting Approval',
            VisitorEntry.entry_time <= cutoff
        ).all()
        
        for entry in timed_out:
            entry.status = 'Checked In'
            entry.approval_time = datetime.now(UTC).replace(tzinfo=None)
            entry.resident_action = 'Auto-Approved'
            entry.action_timestamp = datetime.now(UTC).replace(tzinfo=None)
            
            if entry.ring_start_time:
                elapsed = (entry.action_timestamp - entry.ring_start_time).total_seconds()
                entry.ring_duration = min(12, int(elapsed))
                entry.ring_end_time = entry.ring_start_time + timedelta(seconds=entry.ring_duration)
            else:
                entry.ring_duration = 0
                
            # Create VisitorApproval record
            approval = VisitorApproval(
                visitor_entry_id=entry.id,
                resident_id=entry.resident_id,
                status='Approved',
                approval_type='Once',
                remarks='Auto-Approved (Timeout)',
                actioned_at=datetime.now(UTC).replace(tzinfo=None)
            )
            db.session.add(approval)
            
            # Log VMS Audit
            log_vms_audit(entry.id, "Auto-Approved", "System auto-approved after 5 minutes timeout policy.")
            
            # Allocate parking slot if vehicle present
            if entry.visitor and entry.visitor.vehicle_number:
                allocate_parking_for_entry(entry, entry.visitor.vehicle_number)
                
            # Trigger notification
            res_profile = Resident.query.get(entry.resident_id)
            if res_profile and res_profile.user_id:
                create_vms_notification(
                    res_profile.user_id,
                    entry.id,
                    'Visitor Approved',
                    f"Visitor {entry.visitor.name} was auto-approved by system policy."
                )
        if timed_out:
            db.session.commit()
    except Exception as e:
        print(f"Error processing auto approvals: {e}")
        db.session.rollback()

def utc_to_local(dt):
    """Convert a naive UTC datetime to local time using the configured timezone."""
    if not dt:
        return None
    try:
        import pytz
        tz = pytz.timezone(get_system_timezone())
        return dt.replace(tzinfo=pytz.utc).astimezone(tz).replace(tzinfo=None)
    except Exception:
        # Safe fallback: use OS clock offset
        now_local = datetime.now()
        now_utc = datetime.now(UTC).replace(tzinfo=None)
        return dt + (now_local - now_utc)

def local_to_utc(dt):
    """Convert a naive local datetime to UTC using the configured timezone."""
    if not dt:
        return None
    try:
        import pytz
        tz = pytz.timezone(get_system_timezone())
        local_dt = tz.localize(dt)
        return local_dt.astimezone(pytz.utc).replace(tzinfo=None)
    except Exception:
        now_local = datetime.now()
        now_utc = datetime.now(UTC).replace(tzinfo=None)
        return dt - (now_local - now_utc)

# --- Sub Menu 1: Visitor Dashboard ---
@visitor_bp.route('/dashboard')
@login_required
@roles_required('SUPER ADMIN', 'admin')
def dashboard():
    import pytz
    tz_name = get_system_timezone()
    tz = pytz.timezone(tz_name)
    local_now = datetime.now(pytz.utc).astimezone(tz)
    today = local_now.date()
    start_today_local = datetime.combine(today, time.min)
    end_today_local = datetime.combine(today, time.max)
    
    # Adjust boundaries to UTC for database matching
    start_today = tz.localize(start_today_local).astimezone(pytz.utc).replace(tzinfo=None)
    end_today = tz.localize(end_today_local).astimezone(pytz.utc).replace(tzinfo=None)
    
    # Real-time KPIs
    visitors_inside = VisitorEntry.query.filter_by(status='Checked In').count()
    today_visitors = VisitorEntry.query.filter(VisitorEntry.entry_time >= start_today, VisitorEntry.entry_time <= end_today).count()
    expected_visitors = (VisitorQRPass.query.filter_by(visit_date=today, status='Pending').count() +
                         VisitorOTPPass.query.filter_by(visit_date=today, status='Pending').count())
    awaiting_approval = VisitorEntry.query.filter_by(status='Awaiting Approval').count()
    denied_visitors = VisitorEntry.query.filter_by(status='Denied').count()
    
    completed_visits = VisitorEntry.query.filter(
        VisitorEntry.status == 'Checked Out',
        VisitorEntry.entry_time >= start_today,
        VisitorEntry.entry_time <= end_today
    ).count()
    
    delivery_inside = VisitorEntry.query.filter_by(visitor_type='Delivery', status='Checked In').count()
    service_inside = VisitorEntry.query.filter_by(visitor_type='Service Provider', status='Checked In').count()
    
    frequent_count = Visitor.query.filter_by(is_favourite=True).count()
    
    # Calculate Average Approval Time & Average Duration for today (both in UTC)
    today_approved_entries = VisitorEntry.query.filter(
        VisitorEntry.approval_time >= start_today,
        VisitorEntry.approval_time <= end_today
    ).all()
    
    total_app_time = 0
    app_count = 0
    for e in today_approved_entries:
        if e.approval_time and e.entry_time:
            diff = (e.approval_time - e.entry_time).total_seconds()
            if diff >= 0:
                total_app_time += diff
                app_count += 1
    avg_approval_time = round((total_app_time / app_count) / 60, 1) if app_count > 0 else 0
    
    today_completed_exits = VisitorExit.query.filter(
        VisitorExit.exit_time >= start_today,
        VisitorExit.exit_time <= end_today
    ).all()
    
    durations = [ex.duration_mins for ex in today_completed_exits if ex.duration_mins is not None]
    avg_visit_duration = round(sum(durations) / len(durations), 1) if durations else 0
    
    kpis = {
        'visitors_inside': visitors_inside,
        'today_visitors': today_visitors,
        'expected_visitors': expected_visitors,
        'awaiting_approval': awaiting_approval,
        'denied_visitors': denied_visitors,
        'completed_visits': completed_visits,
        'delivery_inside': delivery_inside,
        'service_inside': service_inside,
        'frequent_count': frequent_count,
        'avg_approval_time': avg_approval_time,
        'avg_visit_duration': avg_visit_duration
    }
    
    clusters = Cluster.query.filter_by(status='Active').order_by(Cluster.name).all()
    towers = Tower.query.filter_by(status='Active').order_by(Tower.name).all()
    
    return render_template('visitor/dashboard.html', kpis=kpis, clusters=clusters, towers=towers)

@visitor_bp.route('/api/analytics-data')
@login_required
@roles_required('SUPER ADMIN', 'admin')
def get_analytics_data():
    date_range = request.args.get('date_range', 'last_7_days')
    cluster_id = request.args.get('cluster_id', 'all')
    tower_id = request.args.get('tower_id', 'all')

    import pytz
    tz_name = get_system_timezone()
    tz = pytz.timezone(tz_name)
    local_now = datetime.now(pytz.utc).astimezone(tz)
    today = local_now.date()
    
    def to_utc(dt_naive):
        return tz.localize(dt_naive).astimezone(pytz.utc).replace(tzinfo=None)

    start_date = None
    end_date = to_utc(datetime.combine(today, time.max))
    
    if date_range == 'today':
        start_date = to_utc(datetime.combine(today, time.min))
    elif date_range == 'yesterday':
        yesterday = today - timedelta(days=1)
        start_date = to_utc(datetime.combine(yesterday, time.min))
        end_date = to_utc(datetime.combine(yesterday, time.max))
    elif date_range == 'last_30_days':
        start_date = to_utc(datetime.combine(today - timedelta(days=30), time.min))
    elif date_range == 'this_month':
        start_date = to_utc(datetime.combine(today.replace(day=1), time.min))
    else: # default: last_7_days
        start_date = to_utc(datetime.combine(today - timedelta(days=6), time.min))

    # Base queries for count calculations
    # KPIs
    q_entries = VisitorEntry.query
    if start_date:
        q_entries = q_entries.filter(VisitorEntry.entry_time >= start_date)
    if end_date:
        q_entries = q_entries.filter(VisitorEntry.entry_time <= end_date)
        
    if cluster_id != 'all':
        q_entries = q_entries.filter(VisitorEntry.cluster_id == int(cluster_id))
    if tower_id != 'all':
        q_entries = q_entries.filter(VisitorEntry.tower_id == int(tower_id))

    visitors_inside = q_entries.filter_by(status='Checked In').count()
    today_visitors = q_entries.count()
    
    # Expected visitors count filter
    pass_start_date = start_date.date() if start_date else today
    pass_end_date = end_date.date() if end_date else today
    
    qr_q = VisitorQRPass.query.filter(VisitorQRPass.visit_date >= pass_start_date, VisitorQRPass.visit_date <= pass_end_date, VisitorQRPass.status == 'Pending')
    otp_q = VisitorOTPPass.query.filter(VisitorOTPPass.visit_date >= pass_start_date, VisitorOTPPass.visit_date <= pass_end_date, VisitorOTPPass.status == 'Pending')
    if cluster_id != 'all':
        qr_q = qr_q.join(Resident).filter(Resident.cluster_id == int(cluster_id))
        otp_q = otp_q.join(Resident).filter(Resident.cluster_id == int(cluster_id))
    if tower_id != 'all':
        qr_q = qr_q.join(Resident).filter(Resident.tower_id == int(tower_id))
        otp_q = otp_q.join(Resident).filter(Resident.tower_id == int(tower_id))
    expected_visitors = qr_q.count() + otp_q.count()
    
    awaiting_approval = q_entries.filter_by(status='Awaiting Approval').count()
    denied_visitors = q_entries.filter_by(status='Denied').count()
    completed_visits = q_entries.filter_by(status='Checked Out').count()
    delivery_inside = q_entries.filter_by(visitor_type='Delivery', status='Checked In').count()
    service_inside = q_entries.filter_by(visitor_type='Service Provider', status='Checked In').count()
    
    # Whitelisted count
    fav_q = Visitor.query.filter_by(is_favourite=True)
    if cluster_id != 'all' or tower_id != 'all':
        fav_q = fav_q.join(Resident)
        if cluster_id != 'all':
            fav_q = fav_q.filter(Resident.cluster_id == int(cluster_id))
        if tower_id != 'all':
            fav_q = fav_q.filter(Resident.tower_id == int(tower_id))
    frequent_count = fav_q.count()

    # Avg approval time computed in DB
    is_mysql = 'mysql' in str(db.engine.url)
    if is_mysql:
        avg_app_time_q = db.session.query(
            func.avg(func.timestampdiff(db.text('SECOND'), VisitorEntry.entry_time, VisitorEntry.approval_time))
        )
    else:
        avg_app_time_q = db.session.query(
            func.avg(func.strftime('%s', VisitorEntry.approval_time) - func.strftime('%s', VisitorEntry.entry_time))
        )

    avg_app_time_q = avg_app_time_q.filter(
        VisitorEntry.approval_time.isnot(None), 
        VisitorEntry.entry_time.isnot(None),
        VisitorEntry.approval_time >= VisitorEntry.entry_time
    )
    if start_date:
        avg_app_time_q = avg_app_time_q.filter(VisitorEntry.entry_time >= start_date)
    if end_date:
        avg_app_time_q = avg_app_time_q.filter(VisitorEntry.entry_time <= end_date)
    if cluster_id != 'all':
        avg_app_time_q = avg_app_time_q.filter(VisitorEntry.cluster_id == int(cluster_id))
    if tower_id != 'all':
        avg_app_time_q = avg_app_time_q.filter(VisitorEntry.tower_id == int(tower_id))
        
    avg_seconds = avg_app_time_q.scalar()
    avg_approval_time = round((avg_seconds / 60), 1) if avg_seconds is not None else 0
    
    # Avg visit duration computed in DB
    avg_duration_q = db.session.query(
        func.avg(VisitorExit.duration_mins)
    ).join(VisitorEntry).filter(VisitorEntry.entry_time >= start_date, VisitorEntry.entry_time <= end_date)
    if cluster_id != 'all':
        avg_duration_q = avg_duration_q.filter(VisitorEntry.cluster_id == int(cluster_id))
    if tower_id != 'all':
        avg_duration_q = avg_duration_q.filter(VisitorEntry.tower_id == int(tower_id))
    
    avg_duration = avg_duration_q.scalar()
    avg_visit_duration = round(avg_duration, 1) if avg_duration is not None else 0

    kpi_data = {
        'visitors_inside': visitors_inside,
        'today_visitors': today_visitors,
        'expected_visitors': expected_visitors,
        'awaiting_approval': awaiting_approval,
        'denied_visitors': denied_visitors,
        'completed_visits': completed_visits,
        'delivery_inside': delivery_inside,
        'service_inside': service_inside,
        'frequent_count': frequent_count,
        'avg_approval_time': avg_approval_time,
        'avg_visit_duration': avg_visit_duration
    }

    # 1. Visitor Trend Chart (Last 7 Days) - Single Group By Query
    trend_labels = []
    trend_total = []
    trend_delivery = []
    
    day_map = {}
    for i in range(6, -1, -1):
        d = today - timedelta(days=i)
        day_str = d.strftime('%Y-%m-%d')
        day_map[day_str] = {'total': 0, 'delivery': 0}
        trend_labels.append(d.strftime('%a %d'))
        
    start_trend = to_utc(datetime.combine(today - timedelta(days=6), time.min))
    
    offset_seconds = int(tz.utcoffset(datetime.now()).total_seconds())
    offset_sign = '+' if offset_seconds >= 0 else '-'
    abs_seconds = abs(offset_seconds)
    offset_str = f"{offset_sign}{abs_seconds} seconds"
    
    if is_mysql:
        trend_q = db.session.query(
            func.date(func.date_add(VisitorEntry.entry_time, db.text(f"INTERVAL {offset_seconds} SECOND"))),
            func.count(VisitorEntry.id),
            func.sum(db.case((VisitorEntry.visitor_type == 'Delivery', 1), else_=0))
        ).filter(VisitorEntry.entry_time >= start_trend, VisitorEntry.entry_time <= end_date)
    else:
        trend_q = db.session.query(
            func.date(func.datetime(VisitorEntry.entry_time, offset_str)),
            func.count(VisitorEntry.id),
            func.sum(db.case((VisitorEntry.visitor_type == 'Delivery', 1), else_=0))
        ).filter(VisitorEntry.entry_time >= start_trend, VisitorEntry.entry_time <= end_date)
    
    if cluster_id != 'all':
        trend_q = trend_q.filter(VisitorEntry.cluster_id == int(cluster_id))
    if tower_id != 'all':
        trend_q = trend_q.filter(VisitorEntry.tower_id == int(tower_id))
        
    if is_mysql:
        trend_results = trend_q.group_by(func.date(func.date_add(VisitorEntry.entry_time, db.text(f"INTERVAL {offset_seconds} SECOND")))).all()
    else:
        trend_results = trend_q.group_by(func.date(func.datetime(VisitorEntry.entry_time, offset_str))).all()
    for date_val, total_c, delivery_c in trend_results:
        if date_val is None:
            continue
        date_key = date_val if isinstance(date_val, str) else date_val.strftime('%Y-%m-%d')
        if date_key in day_map:
            day_map[date_key]['total'] = total_c
            day_map[date_key]['delivery'] = int(delivery_c) if delivery_c is not None else 0
            
    for i in range(6, -1, -1):
        d = today - timedelta(days=i)
        day_str = d.strftime('%Y-%m-%d')
        trend_total.append(day_map[day_str]['total'])
        trend_delivery.append(day_map[day_str]['delivery'])
        
    trend_chart = {
        'labels': trend_labels,
        'total': trend_total,
        'delivery': trend_delivery
    }

    # 2. Category Distribution Chart
    cat_counts = {cat: 0 for cat in ['Guest', 'Delivery', 'Service Provider', 'Daily Help', 'Emergency', 'Walk-in']}
    
    cat_query = db.session.query(
        VisitorEntry.visitor_type,
        func.count(VisitorEntry.id)
    ).filter(VisitorEntry.entry_time >= start_date, VisitorEntry.entry_time <= end_date)
    
    if cluster_id != 'all':
        cat_query = cat_query.filter(VisitorEntry.cluster_id == int(cluster_id))
    if tower_id != 'all':
        cat_query = cat_query.filter(VisitorEntry.tower_id == int(tower_id))
        
    cat_results = cat_query.group_by(VisitorEntry.visitor_type).all()
    for cat_name, count in cat_results:
        if cat_name in cat_counts:
            cat_counts[cat_name] = count
        
    category_chart = {
        'labels': list(cat_counts.keys()),
        'values': list(cat_counts.values())
    }

    # 3. Peak Visiting Hours Chart - DB Group By
    peak_labels = ['06:00', '08:00', '10:00', '12:00', '14:00', '16:00', '18:00', '20:00', '22:00']
    peak_values = [0] * len(peak_labels)
    
    if is_mysql:
        hour_query = db.session.query(
            func.hour(func.date_add(VisitorEntry.entry_time, db.text(f"INTERVAL {offset_seconds} SECOND"))),
            func.count(VisitorEntry.id)
        ).filter(VisitorEntry.entry_time >= start_date, VisitorEntry.entry_time <= end_date)
    else:
        hour_query = db.session.query(
            func.cast(func.strftime('%H', func.datetime(VisitorEntry.entry_time, offset_str)), db.Integer),
            func.count(VisitorEntry.id)
        ).filter(VisitorEntry.entry_time >= start_date, VisitorEntry.entry_time <= end_date)
    
    if cluster_id != 'all':
        hour_query = hour_query.filter(VisitorEntry.cluster_id == int(cluster_id))
    if tower_id != 'all':
        hour_query = hour_query.filter(VisitorEntry.tower_id == int(tower_id))
        
    if is_mysql:
        hour_results = hour_query.group_by(func.hour(func.date_add(VisitorEntry.entry_time, db.text(f"INTERVAL {offset_seconds} SECOND")))).all()
    else:
        hour_results = hour_query.group_by(func.cast(func.strftime('%H', func.datetime(VisitorEntry.entry_time, offset_str)), db.Integer)).all()
    for h, count in hour_results:
        if h is None:
            continue
        if 6 <= h < 8:
            peak_values[0] += count
        elif 8 <= h < 10:
            peak_values[1] += count
        elif 10 <= h < 12:
            peak_values[2] += count
        elif 12 <= h < 14:
            peak_values[3] += count
        elif 14 <= h < 16:
            peak_values[4] += count
        elif 16 <= h < 18:
            peak_values[5] += count
        elif 18 <= h < 20:
            peak_values[6] += count
        elif 20 <= h < 22:
            peak_values[7] += count
        elif 22 <= h or h < 6:
            peak_values[8] += count
            
    peak_chart = {
        'labels': peak_labels,
        'values': peak_values
    }

    # 4. Tower-wise Visitors Chart - DB Group By
    tower_labels = []
    tower_values = []
    
    tower_names_query = db.session.query(Tower.id, Tower.name).filter_by(status='Active')
    if cluster_id != 'all':
        tower_names_query = tower_names_query.filter(Tower.cluster_id == int(cluster_id))
    towers_list = tower_names_query.order_by(Tower.name).all()
    
    tower_counts = {t[0]: 0 for t in towers_list}
    
    t_query = db.session.query(
        VisitorEntry.tower_id,
        func.count(VisitorEntry.id)
    ).filter(VisitorEntry.entry_time >= start_date, VisitorEntry.entry_time <= end_date)
    
    if cluster_id != 'all':
        t_query = t_query.filter(VisitorEntry.cluster_id == int(cluster_id))
    if tower_id != 'all':
        t_query = t_query.filter(VisitorEntry.tower_id == int(tower_id))
        
    t_results = t_query.group_by(VisitorEntry.tower_id).all()
    for t_id, count in t_results:
        if t_id in tower_counts:
            tower_counts[t_id] = count
            
    for t_id, t_name in towers_list:
        tower_labels.append(t_name)
        tower_values.append(tower_counts[t_id])
        
    tower_chart = {
        'labels': tower_labels,
        'values': tower_values
    }

    return jsonify({
        'kpis': kpi_data,
        'trend_chart': trend_chart,
        'category_chart': category_chart,
        'peak_chart': peak_chart,
        'tower_chart': tower_chart
    })

# --- Sub Menu 2 & 8 & 9 & 10 & 13: Visitor Entry (Guard Console) ---
@visitor_bp.route('/gate')
@login_required
@roles_required('SUPER ADMIN', 'admin', 'Security Guard')
def gate_console():
    # Process any timed-out visitor entries
    process_auto_approvals()

    # Active visitors inside
    active_visitors = VisitorEntry.query.filter(VisitorEntry.status.in_(['Checked In', 'Awaiting Approval'])).order_by(VisitorEntry.entry_time.desc()).all()
    
    # Config parameters
    enable_photo = get_vms_setting('enable_photo_capture', 'Yes') == 'Yes'
    allow_walk_in = get_vms_setting('allow_walk_in', 'Yes') == 'Yes'
    
    # Dropdown arrays with robust default fallbacks if database values are empty
    categories = json.loads(get_vms_setting('visitor_categories', '[]'))
    if not categories:
        categories = ["Guest", "Delivery", "Service Provider", "Emergency"]
    id_types = json.loads(get_vms_setting('id_types', '[]'))
    if not id_types:
        id_types = ["Aadhaar Card", "PAN Card", "Driving License", "Voter ID", "Passport", "Company ID", "Other"]
    purposes = json.loads(get_vms_setting('purpose_master', '[]'))
    if not purposes:
        purposes = ["Social Visit", "Delivery", "Maintenance", "Housekeeping", "Official Work", "Personal", "Other"]
    delivery_companies = json.loads(get_vms_setting('delivery_companies', '[]'))
    if not delivery_companies:
        delivery_companies = ["Amazon", "Flipkart", "Swiggy", "Zomato", "Blinkit", "Zepto", "BigBasket", "Dunzo", "Delhivery", "Blue Dart", "Courier", "Custom Delivery"]
    service_categories = json.loads(get_vms_setting('service_categories', '[]'))
    if not service_categories:
        service_categories = ["Electrician", "Plumber", "Housekeeping", "Painter", "Interior", "Internet", "Gas", "Carpenter", "Appliance Repair", "AC Service", "Other"]
    
    # Active daily help master list
    daily_helps = Visitor.query.filter(Visitor.frequent_visitor_type != None).all()
    
    # Clusters, Towers
    clusters = Cluster.query.filter_by(status='Active').all()
    
    return render_template('visitor/gate_console.html',
                           active_visitors=active_visitors,
                           enable_photo=enable_photo,
                           allow_walk_in=allow_walk_in,
                           categories=categories,
                           id_types=id_types,
                           purposes=purposes,
                           delivery_companies=delivery_companies,
                           service_categories=service_categories,
                           daily_helps=daily_helps,
                           clusters=clusters,
                           to_local=utc_to_local)

@visitor_bp.route('/api/gate/active', methods=['GET'])
def api_gate_active():
    try:
        active_visitors = VisitorEntry.query.filter(VisitorEntry.status.in_(['Checked In', 'Awaiting Approval'])).order_by(VisitorEntry.entry_time.desc()).all()
        visitors_list = []
        for entry in active_visitors:
            visitors_list.append({
                'id': entry.id,
                'name': entry.visitor.name if entry.visitor else "Unknown",
                'mobile': entry.visitor.mobile if entry.visitor else "",
                'visitorType': entry.visitor_type,
                'purpose': entry.purpose,
                'status': entry.status,
                'entryTime': entry.entry_time.isoformat() if entry.entry_time else None,
                'flat': f"{entry.tower.name}-{entry.flat.flat_number}" if entry.tower and entry.flat else "",
                'vehicle': entry.visitor.vehicle_number if (entry.visitor and entry.visitor.vehicle_number) else "",
            })
        return jsonify({'success': True, 'visitors': visitors_list})
    except Exception as e:
        current_app.logger.error(f"Error in api_gate_active: {e}")
        return jsonify({'success': False, 'message': f"Server error: {str(e)}"}), 500

@visitor_bp.route('/api/config', methods=['GET'])
def get_vms_config():
    purposes = json.loads(get_vms_setting('purpose_master', '[]')) or [
        "Social Visit",
        "Delivery",
        "Maintenance",
        "Housekeeping",
        "Official Work",
        "Personal",
        "Other"
    ]
    delivery_companies = json.loads(get_vms_setting('delivery_companies', '[]')) or [
        "Amazon",
        "Flipkart",
        "Swiggy",
        "Zomato",
        "Blinkit",
        "Zepto",
        "BigBasket",
        "Dunzo",
        "Delhivery",
        "Blue Dart",
        "Courier",
        "Custom Delivery"
    ]
    service_categories = json.loads(get_vms_setting('service_categories', '[]')) or [
        "Electrician",
        "Plumber",
        "Housekeeping",
        "Painter",
        "Interior",
        "Internet",
        "Gas",
        "Carpenter",
        "Appliance Repair",
        "AC Service",
        "Other"
    ]
    return jsonify({
        'success': True,
        'purposes': purposes,
        'delivery_companies': delivery_companies,
        'service_categories': service_categories
    })

# Create Visitor Entry (Walk-In, Delivery, Service, Emergency)
@visitor_bp.route('/entry/create', methods=['POST'])
@csrf.exempt
@login_required
@roles_required('SUPER ADMIN', 'admin', 'Security Guard')
def create_entry():
    # support both json and form data
    if request.is_json:
        data = request.get_json() or {}
    else:
        data = request.form or {}
        
    visitor_type = data.get('visitor_type')  # Guest, Delivery, Service Provider, Daily Help, Emergency, Walk-in
    name = data.get('visitor_name', '').strip() if data.get('visitor_name') else ''
    mobile = data.get('mobile_number', '').strip() if data.get('mobile_number') else ''
    gender = data.get('gender')
    company = data.get('company_name', '').strip() if data.get('company_name') else ''
    vehicle = data.get('vehicle_number', '').strip() if data.get('vehicle_number') else ''
    id_type = data.get('id_proof_type')
    id_number = data.get('id_proof_number', '').strip() if data.get('id_proof_number') else ''
    purpose = data.get('purpose_of_visit')
    
    resident_id = data.get('resident_id')
    flat_id = data.get('flat_id')
    tower_id = data.get('tower_id')
    cluster_id = data.get('cluster_id')
    
    # Resolve flat_id, tower_id, cluster_id, resident_id from flat number if needed
    from app.models import Flat, Resident
    resolved_flat = None
    if flat_id:
        try:
            resolved_flat = Flat.query.get(int(flat_id))
        except (ValueError, TypeError):
            pass
        if not resolved_flat:
            resolved_flat = Flat.query.filter_by(flat_number=str(flat_id)).first()
            
    if resolved_flat:
        flat_id = resolved_flat.id
        tower_id = resolved_flat.tower_id
        cluster_id = resolved_flat.cluster_id
        if not resident_id:
            res = Resident.query.filter_by(flat_id=flat_id, status='Active').first()
            if res:
                resident_id = res.id
    
    try:
        num_visitors = int(data.get('num_visitors', 1))
    except (ValueError, TypeError):
        num_visitors = 1
        
    carrying_material = data.get('carrying_material') == 'Yes'
    material_details = data.get('material_details', '').strip() if data.get('material_details') else ''
    expected_duration = data.get('expected_duration')
    remarks = data.get('remarks', '').strip() if data.get('remarks') else ''
    photo_data = data.get('visitor_photo_data')  # Base64 webcam capture
    
    # Emergency bypass rules
    is_emergency = visitor_type == 'Emergency'
    
    is_api = request.is_json or request.headers.get('Accept') == 'application/json'
    
    if not name or not mobile:
        msg = "Visitor Name and Mobile Number are required."
        if is_api:
            return jsonify({'success': False, 'message': msg}), 400
        flash(msg, "danger")
        return redirect(url_for('visitor.gate_console'))
        
    # Vehicle number is mandatory
    if not vehicle:
        msg = "Vehicle Number is required. Enter NA if the visitor has not arrived with a vehicle."
        if is_api:
            return jsonify({'success': False, 'message': msg}), 400
        flash(msg, "danger")
        return redirect(url_for('visitor.gate_console'))
        
    if not validate_indian_vehicle_number(vehicle):
        msg = f"Invalid vehicle number format: '{vehicle}'. Must match standard Indian or BH series format, or NA."
        if is_api:
            return jsonify({'success': False, 'message': msg}), 400
        flash(msg, "danger")
        return redirect(url_for('visitor.gate_console'))
        
    # Check Blacklist
    blacklist_check = VisitorBlacklist.query.filter_by(mobile=mobile).first()
    if blacklist_check:
        log_vms_audit(None, "Access Blocked (Blacklist)", f"Attempted entry for {name} ({mobile}) - Reason: {blacklist_check.reason}")
        msg = f"ENTRY DENIED! Visitor '{name}' is blacklisted. Reason: {blacklist_check.reason}"
        if is_api:
            return jsonify({'success': False, 'message': msg}), 403
        flash(msg, "danger")
        return redirect(url_for('visitor.gate_console'))
        
    # Check if Resident validation is selected (except for Emergency)
    if not is_emergency and (not flat_id or not resident_id):
        msg = "Please select a target Flat and Resident for this visitor."
        if is_api:
            return jsonify({'success': False, 'message': msg}), 400
        flash(msg, "danger")
        return redirect(url_for('visitor.gate_console'))
        
    # Fetch or Create Visitor Identity Master
    visitor = Visitor.query.filter_by(mobile=mobile).first()
    if not visitor:
        visitor = Visitor(
            name=name,
            mobile=mobile,
            gender=gender,
            company_name=company,
            vehicle_number=vehicle,
            id_proof_type=id_type,
            id_proof_number=id_number
        )
        db.session.add(visitor)
        db.session.commit()
    else:
        # Update existing details
        if gender: visitor.gender = gender
        if company: visitor.company_name = company
        if vehicle: visitor.vehicle_number = vehicle
        if id_type: visitor.id_proof_type = id_type
        if id_number: visitor.id_proof_number = id_number
        db.session.commit()
        
    # Handle Photo Capture
    upload_url = None
    if photo_data and photo_data.startswith('data:image'):
        try:
            import base64
            import io
            from app.utils.helpers import upload_file
            img_format, img_str = photo_data.split(';base64,')
            ext = img_format.split('/')[-1]
            filename = f"visitor_{uuid.uuid4().hex}.{ext}"
            
            img_bytes = base64.b64decode(img_str)
            img_file = io.BytesIO(img_bytes)
            
            uploaded_path = upload_file(img_file, filename, subfolder='visitors')
            if uploaded_path.startswith('http'):
                upload_url = uploaded_path
            else:
                upload_url = f"/static/{uploaded_path}"
            
            visitor.photo_url = upload_url
            db.session.commit()
        except Exception as e:
            print(f"Error saving webcam capture: {e}")
            
    # Resolve flat hierarchy (if Emergency, target first active flat or admin user)
    if is_emergency:
        # Emergency defaults to the default cluster/tower/flat setup to preserve integrity
        first_flat = Flat.query.first()
        flat_id = first_flat.id if first_flat else None
        tower_id = first_flat.tower_id if first_flat else None
        cluster_id = first_flat.cluster_id if first_flat else None
        first_res = Resident.query.filter_by(status='Active').first()
        resident_id = first_res.id if first_res else None
        
    # Auto-approval / status resolver
    approval_enabled = get_vms_setting('enable_visitor_approval', 'Yes') == 'Yes'
    if is_emergency:
        status = 'Checked In'
    elif not approval_enabled or visitor_type == 'Daily Help':
        status = 'Checked In'
    else:
        status = 'Awaiting Approval'
        
    entry = VisitorEntry(
        visitor_id=visitor.id,
        visitor_type=visitor_type,
        purpose=purpose,
        resident_id=resident_id,
        flat_id=flat_id,
        tower_id=tower_id,
        cluster_id=cluster_id,
        security_guard_id=current_user.id,
        num_visitors=num_visitors,
        carrying_material=carrying_material,
        material_details=material_details,
        expected_duration_mins=int(expected_duration) if expected_duration else None,
        remarks=remarks,
        status=status,
        entry_gate=request.form.get('entry_gate', 'Main Gate')
    )
    db.session.add(entry)
    db.session.commit()
    
    # Save Photo mapping to entry
    if upload_url:
        photo = VisitorPhoto(
            visitor_id=visitor.id,
            visitor_entry_id=entry.id,
            photo_url=upload_url,
            photo_type='Entry'
        )
        db.session.add(photo)
        db.session.commit()
        
    if status == 'Checked In' and vehicle:
        p_slot = allocate_parking_for_entry(entry, vehicle)
        if p_slot:
            flash(f"Parking Slot {p_slot.slot_number} occupied successfully.", "info")
        else:
            flash("No Visitor Parking Available", "warning")
        
    # Log Audit & notifications
    if is_emergency:
        log_vms_audit(entry.id, "Emergency Entry Bypassed", f"Category: {purpose}. Guard: {current_user.username}")
        flash("EMERGENCY ENTRY APPROVED! Incident logged in audits.", "warning")
    elif status == 'Awaiting Approval':
        log_vms_audit(entry.id, "Approval Requested", f"Awaiting Resident Response. Flat ID: {flat_id}")
        
        # Trigger ringing notification for resident's user account
        res_profile = Resident.query.get(resident_id)
        if res_profile and res_profile.user_id:
            msg = f"Visitor {name} is waiting at the gate for purpose: {purpose or 'Meeting'}."
            create_vms_notification(res_profile.user_id, entry.id, 'Visitor Waiting', msg)
            
        flash(f"Visitor registered. Awaiting resident approval...", "info")
    else:
        log_vms_audit(entry.id, "Immediate Check In", f"Check in without approval. Type: {visitor_type}")
        flash(f"Check-in successful! Visitor '{name}' inside society.", "success")
        
    if request.is_json or request.headers.get('Accept') == 'application/json':
        msg = "Visitor registered. Awaiting resident approval..." if status == 'Awaiting Approval' else f"Check-in successful! Visitor '{name}' inside society."
        return jsonify({'success': True, 'message': msg})
        
    return redirect(url_for('visitor.gate_console'))

# --- Sub Menu 7: Visitor Exit Check-Out ---
@visitor_bp.route('/exit/<int:entry_id>', methods=['POST'])
@csrf.exempt
@login_required
@roles_required('SUPER ADMIN', 'admin', 'Security Guard')
def check_out(entry_id):
    entry = VisitorEntry.query.get_or_404(entry_id)
    if entry.status not in ['Checked In', 'Awaiting Approval']:
        msg = "This entry is not active or checked in."
        if request.is_json or request.headers.get('Accept') == 'application/json':
            return jsonify({'success': False, 'message': msg}), 400
        flash(msg, "warning")
        return redirect(url_for('visitor.gate_console'))
        
    is_api = request.is_json or request.headers.get('Accept') == 'application/json'
    
    if entry.status == 'Awaiting Approval':
        entry.status = 'Denied'
        db.session.commit()
        log_vms_audit(entry.id, "Cancelled at Gate", f"Pending request cancelled by guard. Guard: {current_user.username}")
        msg = f"Pending visitor '{entry.visitor.name if entry.visitor else 'Unknown'}' entry request cancelled successfully."
        if is_api:
            return jsonify({'success': True, 'message': msg})
        flash(msg, "success")
        return redirect(url_for('visitor.gate_console'))
        
    exit_time = datetime.now(UTC).replace(tzinfo=None)
    duration = 0
    if entry.entry_time:
        duration = round((exit_time - entry.entry_time).total_seconds() / 60)
        
    json_data = request.get_json(silent=True) or {}
    exit_record = VisitorExit(
        visitor_entry_id=entry.id,
        exit_time=exit_time,
        exit_gate=request.form.get('exit_gate', 'Main Gate') if request.form else json_data.get('exit_gate', 'Main Gate'),
        remarks=request.form.get('exit_remarks', '') if request.form else json_data.get('exit_remarks', ''),
        duration_mins=duration
    )
    db.session.add(exit_record)
    
    entry.status = 'Checked Out'
    
    # Release visitor parking if occupied
    active_tx = ParkingTransaction.query.filter_by(
        visitor_entry_id=entry.id,
        status='Active'
    ).first()
    if active_tx:
        active_tx.exit_time = datetime.utcnow()
        active_tx.duration_mins = int((active_tx.exit_time - active_tx.entry_time).total_seconds() / 60)
        active_tx.status = 'Completed'
        if active_tx.slot:
            active_tx.slot.status = 'Available'
        
    db.session.commit()
    
    # Notify resident of exit
    if entry.resident and entry.resident.user_id:
        local_exit = utc_to_local(exit_time)
        create_vms_notification(
            entry.resident.user_id,
            entry.id,
            'Visitor Exited',
            f"Visitor {entry.visitor.name} has checked out of the society at {local_exit.strftime('%H:%M')}."
        )
        
    log_vms_audit(entry.id, "Checked Out", f"Exit duration: {duration} mins. Gate: {exit_record.exit_gate}")
    msg = f"Check-out successful! Total duration: {duration} minutes."
    if request.is_json or request.headers.get('Accept') == 'application/json':
        return jsonify({'success': True, 'message': msg})
    flash(msg, "success")
    return redirect(url_for('visitor.gate_console'))

# --- Sub Menu 3 & 4 & 5 & 11: Resident Portal & Pre-approvals ---
@visitor_bp.route('/resident')
@login_required
@roles_required('SUPER ADMIN', 'admin', 'users')
def resident_panel():
    # Verify resident profile link
    if current_user.role == 'users' and not current_user.resident:
        flash("No resident profile mapped to this user account. Access denied.", "danger")
        return redirect(url_for('main.dashboard'))
        
    # Process any timed-out visitor entries
    process_auto_approvals()
        
    # Fetch resident context
    now_utc = datetime.now(UTC).replace(tzinfo=None)
    
    import pytz
    tz_name = get_system_timezone()
    tz = pytz.timezone(tz_name)
    local_now = datetime.now(pytz.utc).astimezone(tz)
    today = local_now.date()
    
    if current_user.role in ['SUPER ADMIN', 'admin']:
        # If admin accesses this panel, view overall passes and entries
        qr_passes_raw = VisitorQRPass.query.filter_by(status='Pending').order_by(VisitorQRPass.visit_date.desc()).all()
        otp_passes_raw = VisitorOTPPass.query.filter_by(status='Pending').order_by(VisitorOTPPass.visit_date.desc()).all()
        
        qr_passes = [q for q in qr_passes_raw if q.expiry_time >= now_utc]
        otp_passes = [o for o in otp_passes_raw if o.expiry_time >= now_utc]
        
        favorites = Visitor.query.filter_by(is_favourite=True).all()
        pending_approvals = VisitorEntry.query.filter_by(status='Awaiting Approval').all()
        
        # Dashboard KPIs
        expected_today = sum(1 for p in qr_passes_raw if p.visit_date == today) + \
                         sum(1 for p in otp_passes_raw if p.visit_date == today)
        active_inside = VisitorEntry.query.filter_by(status='Checked In').count()
        approved_passes_count = len(qr_passes) + len(otp_passes)
        pending_approvals_count = len(pending_approvals)
        rejected_count = VisitorEntry.query.filter(
            VisitorEntry.status.in_(['Denied', 'Rejected']) | (VisitorEntry.resident_action == 'Rejected')
        ).count()
        frequent_count = Visitor.query.filter_by(is_favourite=True).count()
        expiring_today = sum(1 for p in qr_passes if p.visit_date == today) + \
                         sum(1 for p in otp_passes if p.visit_date == today)
        
    else:
        res = current_user.resident
        qr_passes_raw = VisitorQRPass.query.filter_by(resident_id=res.id, status='Pending').order_by(VisitorQRPass.visit_date.desc()).all()
        otp_passes_raw = VisitorOTPPass.query.filter_by(resident_id=res.id, status='Pending').order_by(VisitorOTPPass.visit_date.desc()).all()
        
        qr_passes = [q for q in qr_passes_raw if q.expiry_time >= now_utc]
        otp_passes = [o for o in otp_passes_raw if o.expiry_time >= now_utc]
        
        favorites = Visitor.query.filter_by(resident_id=res.id, is_favourite=True).all()
        pending_approvals = VisitorEntry.query.filter_by(resident_id=res.id, status='Awaiting Approval').all()
        
        # Dashboard KPIs
        expected_today = sum(1 for p in qr_passes_raw if p.visit_date == today) + \
                         sum(1 for p in otp_passes_raw if p.visit_date == today)
        active_inside = VisitorEntry.query.filter_by(resident_id=res.id, status='Checked In').count()
        approved_passes_count = len(qr_passes) + len(otp_passes)
        pending_approvals_count = len(pending_approvals)
        rejected_count = VisitorEntry.query.filter_by(resident_id=res.id).filter(
            VisitorEntry.status.in_(['Denied', 'Rejected']) | (VisitorEntry.resident_action == 'Rejected')
        ).count()
        frequent_count = Visitor.query.filter_by(resident_id=res.id, is_favourite=True).count()
        expiring_today = sum(1 for p in qr_passes if p.visit_date == today) + \
                         sum(1 for p in otp_passes if p.visit_date == today)
        
    purposes = json.loads(get_vms_setting('purpose_master', '[]'))
    if not purposes:
        purposes = ["Meeting", "Social Visit", "Delivery", "Maintenance", "Housekeeping", "Official Work", "Personal", "Other"]
    elif "Meeting" not in purposes:
        purposes.insert(0, "Meeting")
    
    for q in qr_passes:
        q.secure_link = f"{request.host_url}visitors/pass/{encrypt_pass_token(q.qr_code_token)}"

    # --- Resident/Admin Dashboard KPIs & Graph Data ---
    month_start = today.replace(day=1)
    last_month_end = month_start - timedelta(days=1)
    last_month_start = last_month_end.replace(day=1)
    
    visitors_this_month = 0
    visitors_last_month = 0
    last_7_days = []

    if current_user.role in ['SUPER ADMIN', 'admin']:
        # Admin gets entire tenant data
        visitors_this_month = VisitorEntry.query.filter(
            func.date(VisitorEntry.entry_time) >= month_start,
            func.date(VisitorEntry.entry_time) <= today
        ).count()
        visitors_last_month = VisitorEntry.query.filter(
            func.date(VisitorEntry.entry_time) >= last_month_start,
            func.date(VisitorEntry.entry_time) <= last_month_end
        ).count()
        for i in range(6, -1, -1):
            day = today - timedelta(days=i)
            count = VisitorEntry.query.filter(
                func.date(VisitorEntry.entry_time) == day
            ).count()
            last_7_days.append({'label': day.strftime('%d %b'), 'count': count})
    elif current_user.role == 'users' and current_user.resident:
        # Resident gets their own data
        res_id = current_user.resident.id
        visitors_this_month = VisitorEntry.query.filter(
            VisitorEntry.resident_id == res_id,
            func.date(VisitorEntry.entry_time) >= month_start,
            func.date(VisitorEntry.entry_time) <= today
        ).count()
        visitors_last_month = VisitorEntry.query.filter(
            VisitorEntry.resident_id == res_id,
            func.date(VisitorEntry.entry_time) >= last_month_start,
            func.date(VisitorEntry.entry_time) <= last_month_end
        ).count()
        for i in range(6, -1, -1):
            day = today - timedelta(days=i)
            count = VisitorEntry.query.filter(
                VisitorEntry.resident_id == res_id,
                func.date(VisitorEntry.entry_time) == day
            ).count()
            last_7_days.append({'label': day.strftime('%d %b'), 'count': count})

    return render_template('visitor/resident_panel.html',
                           qr_passes=qr_passes,
                           otp_passes=otp_passes,
                           favorites=favorites,
                           pending_approvals=pending_approvals,
                           purposes=purposes,
                           visitors_this_month=visitors_this_month,
                           visitors_last_month=visitors_last_month,
                           last_7_days=last_7_days,
                           expected_today=expected_today,
                           active_inside=active_inside,
                           approved_passes_count=approved_passes_count,
                           pending_approvals_count=pending_approvals_count,
                           rejected_count=rejected_count,
                           frequent_count=frequent_count,
                           expiring_today=expiring_today,
                           now=datetime.now(UTC),
                           to_local=utc_to_local)


@visitor_bp.route('/resident/reports/api/data', methods=['GET'])
@login_required
@roles_required('SUPER ADMIN', 'admin', 'users')
def resident_reports_api_data():
    from sqlalchemy.orm import joinedload
    
    # Verify resident profile link
    if current_user.role == 'users' and not current_user.resident:
        return jsonify({
            "draw": 1,
            "recordsTotal": 0,
            "recordsFiltered": 0,
            "data": []
        })

    # DataTables parameters
    draw = request.args.get('draw', 1, type=int)
    start = request.args.get('start', 0, type=int)
    length = request.args.get('length', 10, type=int)
    search_value = request.args.get('search[value]', '').strip()

    # Base query
    query = VisitorEntry.query.options(
        joinedload(VisitorEntry.visitor),
        joinedload(VisitorEntry.flat),
        joinedload(VisitorEntry.tower),
        joinedload(VisitorEntry.cluster)
    )

    # Filter by resident if roles == 'users'
    if current_user.role == 'users':
        query = query.filter(VisitorEntry.resident_id == current_user.resident.id)

    # Global search (name, mobile, flat number)
    if search_value:
        search_pattern = f'%{search_value}%'
        query = query.join(VisitorEntry.visitor).join(VisitorEntry.flat).filter(
            or_(
                Visitor.name.ilike(search_pattern),
                Visitor.mobile.ilike(search_pattern),
                Flat.flat_number.ilike(search_pattern)
            )
        )

    # Total records counts
    base_count_query = VisitorEntry.query
    if current_user.role == 'users':
        base_count_query = base_count_query.filter(VisitorEntry.resident_id == current_user.resident.id)
    total_records = base_count_query.count()
    filtered_count = query.count()

    # Ordering (default: entry_time desc)
    query = query.order_by(VisitorEntry.entry_time.desc())

    # Pagination
    entries = query.offset(start).limit(length).all()

    # Timezone helper
    def fmt_time(dt):
        if not dt:
            return '-'
        try:
            import pytz
            from app.models import AppSetting
            tz_row = AppSetting.query.filter_by(key='system_timezone').first()
            tz_name = tz_row.value if tz_row else 'Asia/Kolkata'
            tz = pytz.timezone(tz_name)
            local_dt = dt.replace(tzinfo=pytz.utc).astimezone(tz)
            return local_dt.strftime('%b %d, %I:%M %p')
        except Exception:
            return dt.strftime('%b %d, %I:%M %p')

    data = []
    for e in entries:
        # Resolve photo
        p_url = None
        entry_photo = VisitorPhoto.query.filter_by(visitor_entry_id=e.id, photo_type='Entry').first()
        if entry_photo and entry_photo.photo_url:
            p_url = entry_photo.photo_url
        elif e.visitor and e.visitor.photo_url:
            p_url = e.visitor.photo_url
            
        if not p_url:
            photo_html = '<div class="bg-light rounded border d-flex align-items-center justify-content-center text-muted" style="width: 32px; height: 32px;"><i class="fa-solid fa-user small"></i></div>'
        else:
            if not p_url.startswith('/') and not p_url.startswith('data:'):
                if p_url.startswith('uploads/'):
                    p_url = '/static/' + p_url
                elif not p_url.startswith('static/'):
                    p_url = '/static/uploads/' + p_url
                else:
                    p_url = '/' + p_url
            photo_html = f'<img src="{p_url}" alt="Visitor" class="rounded border shadow-sm" style="width: 32px; height: 32px; object-fit: cover;">'

        # Resolve flat info
        flat_info = f"Flat {e.flat.flat_number}"
        if e.tower:
            flat_info += f" ({e.tower.name})"

        # Response/Action Duration
        if e.ring_duration is not None:
            ring_duration_cell = f'<span class="badge bg-light text-dark border px-2 py-1"><i class="fa-regular fa-clock me-1 text-primary"></i>{e.ring_duration}s</span>'
        else:
            ring_duration_cell = '<span class="text-muted small">-</span>'

        # Action/Status Badge
        if e.resident_action == 'Approved' or e.status == 'Approved' or e.status == 'Checked In':
            status_cell = '<span class="badge bg-success-subtle text-success-emphasis border border-success-subtle px-2 py-1"><i class="fa-solid fa-circle-check me-1"></i>Approved</span>'
        elif e.resident_action == 'Rejected' or e.status == 'Denied':
            status_cell = '<span class="badge bg-danger-subtle text-danger-emphasis border border-danger-subtle px-2 py-1"><i class="fa-solid fa-circle-xmark me-1"></i>Rejected</span>'
        elif e.resident_action == 'Auto-Approved':
            status_cell = '<span class="badge bg-warning-subtle text-warning-emphasis border border-warning-subtle px-2 py-1"><i class="fa-solid fa-robot me-1"></i>Auto-Approved</span>'
        else:
            status_cell = f'<span class="badge bg-light text-dark border px-2 py-1">{e.status}</span>'

        # Action Timestamp
        act_ts = e.action_timestamp or e.approval_time
        action_ts_str = fmt_time(act_ts) if act_ts else '-'

        data.append({
            "photo": photo_html,
            "visitor_name": f'<span class="fw-bold text-dark">{e.visitor.name if e.visitor else "N/A"}</span>',
            "mobile": e.visitor.mobile if e.visitor else "N/A",
            "visitor_type": e.visitor_type or "N/A",
            "flat_info": flat_info,
            "purpose": e.purpose or "N/A",
            "entry_time": fmt_time(e.entry_time),
            "ring_start_time": fmt_time(e.ring_start_time) if e.ring_start_time else 'Not Rung',
            "ring_duration": ring_duration_cell,
            "status": status_cell,
            "action_timestamp": action_ts_str
        })

    return jsonify({
        "draw": draw,
        "recordsTotal": total_records,
        "recordsFiltered": filtered_count,
        "data": data
    })


# Create Pre-approved Pass (QR/OTP)
@visitor_bp.route('/resident/preapprove', methods=['POST'])
@csrf.exempt
@login_required
@roles_required('SUPER ADMIN', 'admin', 'users')
def create_preapproval():
    if current_user.role == 'users' and not current_user.resident:
        flash("No resident profile linked.", "danger")
        return redirect(url_for('main.dashboard'))
        
    resident_id = current_user.resident.id if current_user.role == 'users' else request.form.get('resident_id')
    if not resident_id:
        flash("Target resident selection is required.", "danger")
        return redirect(url_for('visitor.resident_panel'))
    try:
        resident_id = int(resident_id)
    except (ValueError, TypeError):
        flash("Invalid resident selection.", "danger")
        return redirect(url_for('visitor.resident_panel'))
        
    name = request.form.get('visitor_name', '').strip()
    mobile = request.form.get('mobile', '').strip()
    visit_date_str = request.form.get('visit_date')
    visit_time_str = request.form.get('visit_time')
    purpose = request.form.get('purpose', 'Meeting')
    remarks = request.form.get('remarks', '')
    pass_type = request.form.get('pass_type', 'One Time')  # One Time, Frequent, Multiple...
    generate_type = request.form.get('generate_type', 'both')  # qr, otp, both
    
    if not name or not mobile or not visit_date_str:
        flash("Visitor Name, Mobile Number, and Visit Date are required.", "danger")
        return redirect(url_for('visitor.resident_panel', tab='create'))
        
    if not (mobile.isdigit() and len(mobile) == 10):
        flash("Mobile number must be a 10-digit number.", "danger")
        return redirect(url_for('visitor.resident_panel', tab='create'))
        
    visit_date = datetime.strptime(visit_date_str, '%Y-%m-%d').date()
    
    # Backend validation: check that visit_date is not in the past
    import pytz
    tz = pytz.timezone(get_system_timezone())
    today_local = datetime.now(tz).date()
    if visit_date < today_local:
        flash("Cannot select a date in the past.", "danger")
        return redirect(url_for('visitor.resident_panel', tab='create'))
        
    visit_time = None
    if visit_time_str:
        visit_time = datetime.strptime(visit_time_str, '%H:%M').time()
        
    # Use configured system timezone to convert local pass expiry to UTC correctly
    if pass_type == 'Multiple':
        expiry_date_str = request.form.get('expiry_date')
        if not expiry_date_str:
            flash("Expiry Date is required for multiple entry passes.", "danger")
            return redirect(url_for('visitor.resident_panel', tab='create'))
        expiry_date = datetime.strptime(expiry_date_str, '%Y-%m-%d').date()
        if expiry_date < visit_date:
            flash("Expiry Date cannot be before the Visit Date.", "danger")
            return redirect(url_for('visitor.resident_panel', tab='create'))
        expiry_time_local = datetime.combine(expiry_date, time.max)
    else:
        expiry_time_local = datetime.combine(visit_date, visit_time or time.max)
        
    expiry_time = local_to_utc(expiry_time_local)
    
    import random
    import string
    
    # Generate OTP Code
    otp_code = "".join(random.choices(string.digits, k=6))
    
    # Generate QR Code Token
    qr_token = "VMS-" + "".join(random.choices(string.ascii_uppercase + string.digits, k=12))
    
    # Always generate unified pass containing both QR token and OTP code
    qr_pass = VisitorQRPass(
        resident_id=resident_id,
        visitor_name=name,
        mobile=mobile,
        visit_date=visit_date,
        visit_time=visit_time,
        expiry_time=expiry_time,
        purpose=purpose,
        pass_type=pass_type,
        qr_code_token=qr_token,
        otp_code=otp_code,
        remarks=remarks,
        status='Pending'
    )
    db.session.add(qr_pass)
    db.session.commit()
    log_vms_audit(None, "Pass Created", f"Generated pass for guest {name} ({mobile}). OTP/QR.")
    flash(f"Pre-approved pass created successfully for {name}!", "success")
    return redirect(url_for('visitor.resident_panel', tab='create'))

@visitor_bp.route('/resident/pass/revoke/<int:pass_id>', methods=['POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin', 'users')
def revoke_pass(pass_id):
    qr_pass = VisitorQRPass.query.get_or_404(pass_id)
    # Authorization check
    if current_user.role == 'users':
        if not current_user.resident or qr_pass.resident_id != current_user.resident.id:
            flash("Unauthorized action.", "danger")
            return redirect(url_for('visitor.resident_panel'))
            
    qr_pass.status = 'Cancelled'
    db.session.commit()
    log_vms_audit(None, "Pass Revoked", f"Revoked pass for guest {qr_pass.visitor_name} ({qr_pass.mobile}).")
    flash(f"Pre-approved pass for {qr_pass.visitor_name} has been revoked.", "success")
    return redirect(url_for('visitor.resident_panel', tab='create'))

@visitor_bp.route('/resident/otp-pass/revoke/<int:pass_id>', methods=['POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin', 'users')
def revoke_otp_pass(pass_id):
    otp_pass = VisitorOTPPass.query.get_or_404(pass_id)
    # Authorization check
    if current_user.role == 'users':
        if not current_user.resident or otp_pass.resident_id != current_user.resident.id:
            flash("Unauthorized action.", "danger")
            return redirect(url_for('visitor.resident_panel'))
            
    otp_pass.status = 'Cancelled'
    db.session.commit()
    log_vms_audit(None, "Pass Revoked", f"Revoked OTP pass for guest {otp_pass.visitor_name} ({otp_pass.mobile}).")
    flash(f"Pre-approved OTP pass for {otp_pass.visitor_name} has been revoked.", "success")
    return redirect(url_for('visitor.resident_panel', tab='create'))

# Mark/Unmark Favorite Visitor
@visitor_bp.route('/resident/favorite/<int:visitor_id>', methods=['POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin', 'users')
def toggle_favorite(visitor_id):
    visitor = Visitor.query.get_or_404(visitor_id)
    visitor.is_favourite = not visitor.is_favourite
    db.session.commit()
    state = "favorite" if visitor.is_favourite else "regular"
    flash(f"Visitor '{visitor.name}' marked as {state}.", "success")
    return redirect(url_for('visitor.resident_panel'))

# --- Sub Menu 12: Blacklisted Visitors (Admin Only) ---
@visitor_bp.route('/blacklist')
@login_required
@roles_required('SUPER ADMIN', 'admin')
def blacklist_index():
    blacklist = VisitorBlacklist.query.order_by(VisitorBlacklist.blocked_date.desc()).all()
    return render_template('visitor/blacklist.html', blacklist=blacklist)

@visitor_bp.route('/blacklist/add', methods=['POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def blacklist_add():
    name = request.form.get('name', '').strip()
    mobile = request.form.get('mobile', '').strip()
    reason = request.form.get('reason', '').strip()
    id_proof = request.form.get('id_proof', '').strip()
    
    if not name or not mobile or not reason:
        flash("Name, Mobile, and Block Reason are required.", "danger")
        return redirect(url_for('visitor.blacklist_index'))
        
    existing = VisitorBlacklist.query.filter_by(mobile=mobile).first()
    if existing:
        flash("This mobile number is already blacklisted.", "warning")
        return redirect(url_for('visitor.blacklist_index'))
        
    # Map to Visitor Master if exists
    visitor = Visitor.query.filter_by(mobile=mobile).first()
    visitor_id = visitor.id if visitor else None
    
    if visitor:
        visitor.is_blacklisted = True
        db.session.commit()
        
    block = VisitorBlacklist(
        visitor_id=visitor_id,
        name=name,
        mobile=mobile,
        reason=reason,
        blocked_by=current_user.id,
        id_proof=id_proof
    )
    db.session.add(block)
    db.session.commit()
    
    log_vms_audit(None, "Visitor Blacklisted", f"Blocked Name: {name} Mobile: {mobile}")
    flash(f"Visitor '{name}' has been blacklisted.", "success")
    return redirect(url_for('visitor.blacklist_index'))

@visitor_bp.route('/blacklist/remove/<int:id>', methods=['POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def blacklist_remove(id):
    block = VisitorBlacklist.query.get_or_404(id)
    visitor = Visitor.query.filter_by(mobile=block.mobile).first()
    if visitor:
        visitor.is_blacklisted = False
        
    db.session.delete(block)
    db.session.commit()
    
    log_vms_audit(None, "Visitor Whitelisted", f"Removed Name: {block.name} from blacklist")
    flash(f"Visitor '{block.name}' removed from blacklist.", "success")
    return redirect(url_for('visitor.blacklist_index'))

# --- Sub Menu 14: Visitor Reports ---
@visitor_bp.route('/reports', methods=['GET'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def reports():
    # Only load filter dropdown data — table data comes via AJAX server-side pagination
    clusters = Cluster.query.filter_by(status='Active').all()
    towers = Tower.query.filter_by(status='Active').all()
    categories = json.loads(get_vms_setting('visitor_categories', '[]'))
    
    return render_template('visitor/reports.html',
                           clusters=clusters,
                           towers=towers,
                           categories=categories)


# Server-side DataTables API for Visitor Reports (paginated)
@visitor_bp.route('/reports/api/data', methods=['GET'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def reports_api_data():
    from sqlalchemy.orm import joinedload

    # DataTables server-side parameters
    draw = request.args.get('draw', 1, type=int)
    start = request.args.get('start', 0, type=int)
    length = request.args.get('length', 10, type=int)
    search_value = request.args.get('search[value]', '').strip()

    # Sidebar filters (passed as extra query params)
    start_date_str = request.args.get('start_date')
    end_date_str = request.args.get('end_date')
    tower_id = request.args.get('tower_id')
    cluster_id = request.args.get('cluster_id')
    visitor_type = request.args.get('visitor_type')
    status_filter = request.args.get('status')

    # Base query with eager loading to avoid N+1
    query = VisitorEntry.query.options(
        joinedload(VisitorEntry.visitor),
        joinedload(VisitorEntry.resident),
        joinedload(VisitorEntry.flat),
        joinedload(VisitorEntry.tower),
        joinedload(VisitorEntry.exit_record),
    )

    # Apply sidebar filters
    if start_date_str:
        try:
            sd = datetime.strptime(start_date_str, '%Y-%m-%d')
            query = query.filter(VisitorEntry.entry_time >= sd)
        except ValueError:
            pass
    if end_date_str:
        try:
            ed = datetime.strptime(end_date_str, '%Y-%m-%d') + timedelta(days=1)
            query = query.filter(VisitorEntry.entry_time < ed)
        except ValueError:
            pass
    if tower_id:
        query = query.filter(VisitorEntry.tower_id == int(tower_id))
    if cluster_id:
        query = query.filter(VisitorEntry.cluster_id == int(cluster_id))
    if visitor_type:
        query = query.filter(VisitorEntry.visitor_type == visitor_type)
    if status_filter:
        query = query.filter(VisitorEntry.status == status_filter)

    # Global search (DataTables search box)
    if search_value:
        search_pattern = f'%{search_value}%'
        query = query.join(VisitorEntry.visitor).filter(
            or_(
                Visitor.name.ilike(search_pattern),
                Visitor.mobile.ilike(search_pattern),
                VisitorEntry.visitor_type.ilike(search_pattern),
                VisitorEntry.purpose.ilike(search_pattern),
                VisitorEntry.status.ilike(search_pattern),
            )
        )

    # Total records (before filtering)
    total_records = VisitorEntry.query.count()
    # Filtered records count
    filtered_count = query.count()

    # Sorting — default newest first
    default_col = 7 if current_user.role == 'SUPER ADMIN' else 6
    order_col_idx = request.args.get('order[0][column]', str(default_col), type=int)
    order_dir = request.args.get('order[0][dir]', 'desc')
    if current_user.role == 'SUPER ADMIN':
        order_col_idx = order_col_idx - 1
    col_map = {
        0: Visitor.name,        # Visitor
        1: Visitor.vehicle_number, # Vehicle Number
        2: VisitorEntry.visitor_type,  # Category
        3: VisitorEntry.purpose,       # Purpose
        6: VisitorEntry.entry_time,    # Check-In Time
        9: VisitorEntry.status,        # Status
    }
    sort_col = col_map.get(order_col_idx, VisitorEntry.entry_time)
    if sort_col is not None:
        if order_dir == 'asc':
            query = query.order_by(sort_col.asc())
        else:
            query = query.order_by(sort_col.desc())
    else:
        query = query.order_by(VisitorEntry.entry_time.desc())

    # Pagination
    entries = query.offset(start).limit(length).all()

    # Timezone helper for formatting
    def fmt_time(dt):
        if not dt:
            return 'N/A'
        try:
            import pytz
            from app.models import AppSetting
            tz_row = AppSetting.query.filter_by(key='system_timezone').first()
            tz_name = tz_row.value if tz_row else 'Asia/Kolkata'
            tz = pytz.timezone(tz_name)
            local_dt = dt.replace(tzinfo=pytz.utc).astimezone(tz)
            return local_dt.strftime('%d %b %Y, %I:%M %p')
        except Exception:
            return dt.strftime('%d %b %Y, %I:%M %p') if dt else 'N/A'

    # Build response rows
    data = []
    for e in entries:
        visitor = e.visitor
        exit_rec = e.exit_record

        # Visitor column (name + mobile)
        photo_html = ''
        if visitor.photo_url:
            photo_html = f'<img src="{visitor.photo_url}" alt="Visitor" class="rounded-circle border" style="width:36px;height:36px;object-fit:cover;">'
        else:
            photo_html = '<div style="width:36px;height:36px;border-radius:50%;background:#f1f5f9;display:flex;align-items:center;justify-content:center;color:#64748b;"><i class="fa-solid fa-user small"></i></div>'
        visitor_cell = f'<div class="d-flex align-items-center gap-2">{photo_html}<div><div class="fw-bold text-dark">{visitor.name}</div><small class="text-muted">{visitor.mobile}</small></div></div>'

        # Category badge
        vtype = e.visitor_type or ''
        mapped_vtype = PASS_TYPE_MAPPING.get(vtype, vtype)
        if mapped_vtype == 'Delivery':
            cat_cell = '<span class="badge bg-warning-subtle text-warning border px-2 py-0.5 rounded-pill"><i class="fa-solid fa-truck me-1"></i>Delivery</span>'
        elif mapped_vtype == 'Service Provider':
            cat_cell = '<span class="badge bg-info-subtle text-info border px-2 py-0.5 rounded-pill"><i class="fa-solid fa-screwdriver-wrench me-1"></i>Service</span>'
        elif mapped_vtype == 'Emergency':
            cat_cell = '<span class="badge bg-danger-subtle text-danger border px-2 py-0.5 rounded-pill"><i class="fa-solid fa-triangle-exclamation me-1"></i>Emergency</span>'
        elif mapped_vtype == 'One-Time Entry':
            cat_cell = '<span class="badge bg-primary-subtle text-primary border px-2 py-0.5 rounded-pill"><i class="fa-solid fa-ticket me-1"></i>One-Time Entry</span>'
        elif mapped_vtype == 'Frequent Visitor':
            cat_cell = '<span class="badge bg-purple-subtle text-purple border px-2 py-0.5 rounded-pill"><i class="fa-solid fa-user-clock me-1"></i>Frequent Visitor</span>'
        elif mapped_vtype == 'Multiple Entries':
            cat_cell = '<span class="badge bg-success-subtle text-success border px-2 py-0.5 rounded-pill"><i class="fa-solid fa-repeat me-1"></i>Multiple Entries</span>'
        elif mapped_vtype == 'Family Guest':
            cat_cell = '<span class="badge bg-info-subtle text-info border px-2 py-0.5 rounded-pill"><i class="fa-solid fa-people-roof me-1"></i>Family Guest</span>'
        elif mapped_vtype == 'Event party guest':
            cat_cell = '<span class="badge bg-pink-subtle text-pink border px-2 py-0.5 rounded-pill"><i class="fa-solid fa-cake-candles me-1"></i>Event party guest</span>'
        else:
            cat_cell = f'<span class="badge bg-light text-dark border px-2 py-0.5 rounded-pill">{mapped_vtype}</span>'

        # Tower-Flat
        tower_name = e.tower.name if e.tower else 'N/A'
        flat_num = e.flat.flat_number if e.flat else 'N/A'
        tf_cell = f'<span class="fw-bold">{tower_name}</span> - {flat_num}'

        # Resident
        res_name = e.resident.name if e.resident else 'N/A'

        # Exit time + Duration
        if exit_rec:
            exit_str = fmt_time(exit_rec.exit_time)
            dur_str = f'<span class="fw-semibold text-dark">{exit_rec.duration_mins} mins</span>' if exit_rec.duration_mins else '-'
        else:
            exit_str = '<span class="text-muted italic small">Still Inside</span>'
            dur_str = '-'

        # Status badge
        st = e.status or ''
        if st == 'Checked In':
            st_cell = '<span class="badge bg-success px-2.5 py-1 rounded-pill">Inside</span>'
        elif st == 'Checked Out':
            st_cell = '<span class="badge bg-secondary px-2.5 py-1 rounded-pill">Completed</span>'
        elif st == 'Awaiting Approval':
            st_cell = '<span class="badge bg-warning text-dark px-2.5 py-1 rounded-pill">Awaiting</span>'
        elif st == 'Denied':
            st_cell = '<span class="badge bg-danger px-2.5 py-1 rounded-pill">Denied</span>'
        else:
            st_cell = f'<span class="badge bg-light text-dark px-2.5 py-1 rounded-pill">{st}</span>'

        veh_num = visitor.vehicle_number or 'N/A'
        veh_cell = f'<code>{veh_num}</code>' if visitor.vehicle_number else '<span class="text-muted small">N/A</span>'
        data.append([
            visitor_cell,
            veh_cell,
            cat_cell,
            e.purpose or 'N/A',
            tf_cell,
            res_name,
            fmt_time(e.entry_time),
            exit_str,
            dur_str,
            st_cell,
            e.id,
        ])

    return jsonify({
        'draw': draw,
        'recordsTotal': total_records,
        'recordsFiltered': filtered_count,
        'data': data,
    })


# Bulk Delete API for Visitor Reports (Super Admin only)
@visitor_bp.route('/reports/api/bulk-delete', methods=['POST'])
@login_required
@roles_required('SUPER ADMIN')
def reports_bulk_delete():
    entry_ids = request.json.get('entry_ids', [])
    if not entry_ids:
        return jsonify({'success': False, 'message': 'No entries selected'}), 400

    try:
        deleted_count = VisitorEntry.query.filter(VisitorEntry.id.in_(entry_ids)).delete(synchronize_session=False)
        db.session.commit()
        log_activity('Bulk Delete Visitor Logs', f"Deleted {deleted_count} visitor logs.")
        return jsonify({'success': True, 'message': f'Successfully deleted {deleted_count} logs.'})
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': f'Error: {str(e)}'}), 500


# Export Report API
@visitor_bp.route('/reports/export/<format_type>', methods=['GET'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def export_report(format_type):
    # Retrieve identical filters as UI
    start_date_str = request.args.get('start_date')
    end_date_str = request.args.get('end_date')
    tower_id = request.args.get('tower_id')
    cluster_id = request.args.get('cluster_id')
    visitor_type = request.args.get('visitor_type')
    status = request.args.get('status')
    
    query = VisitorEntry.query
    if start_date_str:
        query = query.filter(VisitorEntry.entry_time >= datetime.strptime(start_date_str, '%Y-%m-%d'))
    if end_date_str:
        query = query.filter(VisitorEntry.entry_time < datetime.strptime(end_date_str, '%Y-%m-%d') + timedelta(days=1))
    if tower_id:
        query = query.filter(VisitorEntry.tower_id == int(tower_id))
    if cluster_id:
        query = query.filter(VisitorEntry.cluster_id == int(cluster_id))
    if visitor_type:
        query = query.filter(VisitorEntry.visitor_type == visitor_type)
    if status:
        query = query.filter(VisitorEntry.status == status)
        
    entries = query.order_by(VisitorEntry.entry_time.desc()).all()
    
    if format_type == 'csv':
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(['Entry ID', 'Visitor Name', 'Mobile', 'Vehicle Number', 'Visitor Type', 'Purpose', 'Tower', 'Flat', 'Resident Name', 'Check-In', 'Check-Out', 'Duration (Mins)', 'Status'])
        
        for e in entries:
            exit_time = e.exit_record.exit_time.strftime('%Y-%m-%d %H:%M') if e.exit_record else 'N/A'
            duration = e.exit_record.duration_mins if e.exit_record else 'N/A'
            writer.writerow([
                e.id,
                e.visitor.name,
                e.visitor.mobile,
                e.visitor.vehicle_number or 'N/A',
                PASS_TYPE_MAPPING.get(e.visitor_type, e.visitor_type),
                e.purpose or 'N/A',
                e.tower.name if e.tower else 'N/A',
                e.flat.flat_number if e.flat else 'N/A',
                e.resident.name if e.resident else 'N/A',
                e.entry_time.strftime('%Y-%m-%d %H:%M') if e.entry_time else 'N/A',
                exit_time,
                duration,
                e.status
            ])
            
        response = current_app.response_class(
            output.getvalue(),
            mimetype='text/csv',
            headers={"Content-disposition": "attachment; filename=vms_report.csv"}
        )
        return response
        
    flash("Export format not supported.", "danger")
    return redirect(url_for('visitor.reports'))

# --- Sub Menu 15: Visitor Settings (Admin Only) ---
@visitor_bp.route('/settings', methods=['GET', 'POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def settings():
    if request.method == 'POST':
        # Update settings key-values
        set_vms_setting('enable_visitor_approval', request.form.get('enable_visitor_approval', 'No'))
        set_vms_setting('enable_photo_capture', request.form.get('enable_photo_capture', 'No'))
        set_vms_setting('enable_qr', request.form.get('enable_qr', 'No'))
        set_vms_setting('enable_otp', request.form.get('enable_otp', 'No'))
        set_vms_setting('allow_walk_in', request.form.get('allow_walk_in', 'No'))
        set_vms_setting('max_visitor_duration', request.form.get('max_visitor_duration', '12'))
        set_vms_setting('ringing_timeout', request.form.get('ringing_timeout', '60'))
        set_vms_setting('auto_checkout_time', request.form.get('auto_checkout_time', '22:00'))
        set_vms_setting('visitor_retention_period', request.form.get('visitor_retention_period', '180'))
        
        # Serialize lists
        set_vms_setting('visitor_categories', json.dumps([x.strip() for x in request.form.get('visitor_categories').split(',') if x.strip()]))
        set_vms_setting('id_types', json.dumps([x.strip() for x in request.form.get('id_types').split(',') if x.strip()]))
        set_vms_setting('purpose_master', json.dumps([x.strip() for x in request.form.get('purpose_master').split(',') if x.strip()]))
        set_vms_setting('delivery_companies', json.dumps([x.strip() for x in request.form.get('delivery_companies').split(',') if x.strip()]))
        set_vms_setting('service_categories', json.dumps([x.strip() for x in request.form.get('service_categories').split(',') if x.strip()]))
        
        # Notification settings map
        notif_map = {
            'app': request.form.get('notif_app') == 'on',
            'email': request.form.get('notif_email') == 'on',
            'sms': request.form.get('notif_sms') == 'on',
            'whatsapp': request.form.get('notif_whatsapp') == 'on'
        }
        set_vms_setting('notification_settings', json.dumps(notif_map))
        
        log_activity('Update VMS Config', 'VMS System parameters modified.')
        flash("VMS configurations updated successfully.", "success")
        return redirect(url_for('visitor.settings'))
        
    # GET settings configuration
    v_cats = json.loads(get_vms_setting('visitor_categories', '[]')) or ["Guest", "Delivery", "Service Provider", "Emergency"]
    v_ids = json.loads(get_vms_setting('id_types', '[]')) or ["Aadhaar Card", "PAN Card", "Driving License", "Voter ID", "Passport", "Company ID", "Other"]
    v_purps = json.loads(get_vms_setting('purpose_master', '[]')) or ["Social Visit", "Delivery", "Maintenance", "Housekeeping", "Official Work", "Personal", "Other"]
    v_deliveries = json.loads(get_vms_setting('delivery_companies', '[]')) or ["Amazon", "Flipkart", "Swiggy", "Zomato", "Blinkit", "Zepto", "BigBasket", "Dunzo", "Delhivery", "Blue Dart", "Courier", "Custom Delivery"]
    v_services = json.loads(get_vms_setting('service_categories', '[]')) or ["Electrician", "Plumber", "Housekeeping", "Painter", "Interior", "Internet", "Gas", "Carpenter", "Appliance Repair", "AC Service", "Other"]

    configs = {
        'enable_visitor_approval': get_vms_setting('enable_visitor_approval', 'Yes'),
        'enable_photo_capture': get_vms_setting('enable_photo_capture', 'Yes'),
        'enable_qr': get_vms_setting('enable_qr', 'Yes'),
        'enable_otp': get_vms_setting('enable_otp', 'Yes'),
        'allow_walk_in': get_vms_setting('allow_walk_in', 'Yes'),
        'max_visitor_duration': get_vms_setting('max_visitor_duration', '12'),
        'ringing_timeout': get_vms_setting('ringing_timeout', '60'),
        'auto_checkout_time': get_vms_setting('auto_checkout_time', '22:00'),
        'visitor_retention_period': get_vms_setting('visitor_retention_period', '180'),
        'visitor_categories': ",".join(v_cats),
        'id_types': ",".join(v_ids),
        'purpose_master': ",".join(v_purps),
        'delivery_companies': ",".join(v_deliveries),
        'service_categories': ",".join(v_services),
        'notification_settings': json.loads(get_vms_setting('notification_settings', '{"app": true}'))
    }
    
    return render_template('visitor/settings.html', configs=configs)

# --- APIs and Real-time helper utilities ---

# API 1: Cascading autosearch flat lookup
@visitor_bp.route('/api/purposes', methods=['GET'])
def get_visitor_purposes():
    purposes = json.loads(get_vms_setting('purpose_master', '[]'))
    return jsonify({'success': True, 'purposes': purposes})

@visitor_bp.route('/api/search-flats', methods=['GET'])
@login_required
def search_flats():
    q = request.args.get('query', '').strip()
    if len(q) < 1:
        return jsonify([])
        
    # Search resident names or flat numbers
    results = Resident.query.join(Flat).join(Tower).filter(
        Resident.status == 'Active',
        or_(
            Resident.name.like(f"%{q}%"),
            Flat.flat_number.like(f"%{q}%")
        )
    ).limit(10).all()
    
    res_list = []
    for r in results:
        res_list.append({
            'resident_id': r.id,
            'resident_name': r.name,
            'resident_mobile': r.mobile,
            'flat_id': r.flat_id,
            'flat_number': r.flat.flat_number,
            'tower_id': r.tower_id,
            'tower_name': r.tower.name,
            'cluster_id': r.cluster_id,
            'cluster_name': r.cluster.name
        })
    return jsonify(res_list)

# API 2: Polling active awaiting approvals (Resident Side Ringing Alert)
@visitor_bp.route('/api/poll-pending-approvals', methods=['GET'])
@login_required
def poll_pending_approvals():
    if current_user.role != 'users' or not current_user.resident:
        return jsonify([])

    process_auto_approvals()

    pending = VisitorEntry.query.filter_by(
        resident_id=current_user.resident.id,
        status='Awaiting Approval'
    ).all()

    # Ring duration: audio plays for first 12 seconds only.
    RING_DURATION_SEC = 12

    out = []
    need_commit = False
    for entry in pending:
        if not entry.ring_start_time:
            entry.ring_start_time = datetime.now(UTC).replace(tzinfo=None)
            db.session.add(entry)
            need_commit = True

        created_sec = (datetime.now(UTC).replace(tzinfo=None) - entry.ring_start_time).total_seconds()
        # is_ringing: True only during the initial 12 second ring window
        is_ringing = created_sec <= RING_DURATION_SEC

        # Resolve captured entry photo first, then fallback to visitor profile, then default avatar SVG
        p_url = None
        entry_photo = VisitorPhoto.query.filter_by(visitor_entry_id=entry.id, photo_type='Entry').first()
        if entry_photo and entry_photo.photo_url:
            p_url = entry_photo.photo_url
        elif entry.visitor and entry.visitor.photo_url:
            p_url = entry.visitor.photo_url
            
        if not p_url:
            p_url = "data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyNCAyNCIgZmlsbD0iI2NiZDVlMSI+PHBhdGggZD0iTTEyIDEyYzIuMjEgMCA0LTEuNzkgNC00cy0xLjc5LTQtNC00LTQgMS43OS00IDQgMS43OSA0IDQgNHptMCAyYy0yLjY3IDAtOCAxLjM0LTggNHYyaDE2di0yYzAtMi42Ni01LjMzLTQtOC00eiIvPjwvc3ZnPg=="
        else:
            if not p_url.startswith('/') and not p_url.startswith('data:'):
                if p_url.startswith('uploads/'):
                    p_url = '/static/' + p_url
                elif not p_url.startswith('static/'):
                    p_url = '/static/uploads/' + p_url
                else:
                    p_url = '/' + p_url

        out.append({
            'entry_id': entry.id,
            'visitor_name': entry.visitor.name,
            'visitor_mobile': entry.visitor.mobile,
            'visitor_type': entry.visitor_type,
            'purpose': entry.purpose or 'N/A',
            'company': entry.visitor.company_name or 'N/A',
            'vehicle': entry.visitor.vehicle_number or 'N/A',
            'flat': entry.flat.flat_number,
            'photo_url': p_url,
            'is_ringing': is_ringing,
            'timeout_remaining': max(0, int(RING_DURATION_SEC - created_sec))
        })
    if need_commit:
        db.session.commit()
    return jsonify(out)

# API 3: Approve/Reject Actions for Resident
@visitor_bp.route('/api/action-approval/<int:entry_id>', methods=['POST'])
@csrf.exempt
@login_required
def action_approval(entry_id):
    action = request.form.get('action')  # Approve, Reject, Approve Limit
    time_limit = request.form.get('time_limit')  # optional minutes
    
    entry = VisitorEntry.query.get_or_404(entry_id)
    
    # Restrict actions to mapped resident (or admins)
    if current_user.role == 'users' and entry.resident_id != current_user.resident.id:
        return jsonify({'success': False, 'message': 'Access Denied'}), 403
        
    # Record ring and action audit log details
    entry.resident_action = 'Approved' if action in ['Approve', 'Approve Limit'] else 'Rejected'
    entry.action_timestamp = datetime.now(UTC).replace(tzinfo=None)
    if entry.ring_start_time:
        elapsed = (entry.action_timestamp - entry.ring_start_time).total_seconds()
        entry.ring_duration = min(12, int(elapsed))
        entry.ring_end_time = entry.ring_start_time + timedelta(seconds=entry.ring_duration)
        
    approval_record = VisitorApproval(
        visitor_entry_id=entry.id,
        resident_id=entry.resident_id,
        status='Approved' if action in ['Approve', 'Approve Limit'] else 'Rejected',
        approval_type='Time Limit' if action == 'Approve Limit' else 'Once',
        time_limit_mins=int(time_limit) if time_limit else None,
        remarks=request.form.get('remarks', ''),
        actioned_at=datetime.now(UTC).replace(tzinfo=None)
    )
    db.session.add(approval_record)
    
    if action in ['Approve', 'Approve Limit']:
        entry.status = 'Checked In'  # Check them in directly upon resident approval
        entry.approval_time = datetime.now(UTC).replace(tzinfo=None)
        entry.approval_time_limit_mins = int(time_limit) if time_limit else None
        
        # Log to audit & flash notification
        log_vms_audit(entry.id, "Approved by Resident", f"Type: {action} Limit: {time_limit} mins.")
        msg = f"Your entry was approved by the resident."
        
        if entry.visitor and entry.visitor.vehicle_number:
            allocate_parking_for_entry(entry, entry.visitor.vehicle_number)
    else:
        entry.status = 'Denied'
        log_vms_audit(entry.id, "Denied by Resident", "Access Denied.")
        msg = f"Your entry was denied."
        
    db.session.commit()
    return jsonify({'success': True, 'message': 'Action recorded successfully.'})

# API 4: Status Polling for Guard Screen
@visitor_bp.route('/api/poll-status/<int:entry_id>', methods=['GET'])
@login_required
def poll_status(entry_id):
    process_auto_approvals()
    entry = VisitorEntry.query.get_or_404(entry_id)
    return jsonify({
        'entry_id': entry.id,
        'status': entry.status,
        'approval_time': entry.approval_time.strftime('%H:%M:%S') if entry.approval_time else None
    })

# API 5: Pre-approved Pass Validation (OTP or QR verification lookup)
@visitor_bp.route('/api/verify-pass', methods=['POST'])
@csrf.exempt
@login_required
@roles_required('SUPER ADMIN', 'admin', 'Security Guard')
def verify_pass():
    code = request.form.get('code', '').strip()
    if not code:
        return jsonify({'success': False, 'message': 'Please enter an OTP or Token.'})
        
    import pytz
    tz_name = get_system_timezone()
    tz = pytz.timezone(tz_name)
    local_now = datetime.now(pytz.utc).astimezone(tz)
    today = local_now.date()
    now_utc = datetime.now(UTC).replace(tzinfo=None)
    
    # 1. Search QR/OTP Pass (unified table)
    qr_pass = VisitorQRPass.query.filter(
        (VisitorQRPass.qr_code_token == code) | (VisitorQRPass.otp_code == code)
    ).first()
    
    if qr_pass:
        # Check Cancelled/Revoked status
        if qr_pass.status == 'Cancelled':
            return jsonify({'success': False, 'message': 'Pass has been cancelled.'})
            
        # Check Expiry
        if qr_pass.status == 'Expired' or qr_pass.expiry_time < now_utc:
            if qr_pass.status != 'Expired':
                qr_pass.status = 'Expired'
                db.session.commit()
            return jsonify({'success': False, 'message': 'Pass has expired.'})
            
        is_multiple = (qr_pass.pass_type == 'Multiple')
        
        if is_multiple:
            # Check validity period start
            if today < qr_pass.visit_date:
                return jsonify({'success': False, 'message': f"Pass is not active yet. Valid from {qr_pass.visit_date}."})
            # Ensure status is active
            if qr_pass.status not in ['Pending', 'Approved']:
                return jsonify({'success': False, 'message': 'Pass is not active.'})
                
            # Search for an active check-in transaction for this pass
            active_entry = VisitorEntry.query.filter_by(
                pass_id=qr_pass.id,
                status='Checked In'
            ).order_by(VisitorEntry.entry_time.desc()).first()
            
            if active_entry:
                # Check Out
                exit_time = datetime.now(UTC).replace(tzinfo=None)
                duration = 0
                if active_entry.entry_time:
                    duration = round((exit_time - active_entry.entry_time).total_seconds() / 60)
                
                exit_record = VisitorExit(
                    visitor_entry_id=active_entry.id,
                    exit_time=exit_time,
                    exit_gate=request.form.get('entry_gate') or request.form.get('exit_gate') or 'Main Gate',
                    remarks='Checked out via Multiple Entry scan',
                    duration_mins=duration
                )
                db.session.add(exit_record)
                active_entry.status = 'Checked Out'
                db.session.commit()
                
                log_vms_audit(active_entry.id, "Pass Checked Out", f"Validated Pass: {code}")
                return jsonify({'success': True, 'message': f"Verified Pass for {qr_pass.visitor_name}! Checked Out."})
                
            else:
                # Check In
                visitor = Visitor.query.filter_by(name=qr_pass.visitor_name).first()
                if not visitor:
                    visitor = Visitor(name=qr_pass.visitor_name, mobile=qr_pass.mobile or '0000000000')
                    db.session.add(visitor)
                    db.session.commit()
                    
                entry = VisitorEntry(
                    visitor_id=visitor.id,
                    visitor_type=qr_pass.pass_type,
                    purpose=qr_pass.purpose,
                    resident_id=qr_pass.resident_id,
                    flat_id=qr_pass.resident.flat_id,
                    tower_id=qr_pass.resident.tower_id,
                    cluster_id=qr_pass.resident.cluster_id,
                    security_guard_id=current_user.id,
                    status='Checked In',
                    remarks=qr_pass.remarks,
                    pass_id=qr_pass.id,
                    entry_gate=request.form.get('entry_gate', 'Main Gate')
                )
                db.session.add(entry)
                db.session.commit()
                
                parking_msg = ""
                if visitor.vehicle_number:
                    p_slot = allocate_parking_for_entry(entry, visitor.vehicle_number)
                    if p_slot:
                        parking_msg = f" Assigned Parking: {p_slot.slot_number}."
                    else:
                        parking_msg = " No Visitor Parking Available."
                        
                log_vms_audit(entry.id, "Pass Checked In", f"Validated Pass: {code}")
                return jsonify({'success': True, 'message': f"Verified Pass for {qr_pass.visitor_name}! Checked In.{parking_msg}"})
                
        else:
            # One-Time Categories
            if qr_pass.visit_date != today:
                return jsonify({'success': False, 'message': f"Pass date mismatch. Expected {qr_pass.visit_date}."})
            if qr_pass.status == 'Approved':
                return jsonify({'success': False, 'message': 'Pass has already been used.'})
            if qr_pass.status != 'Pending':
                return jsonify({'success': False, 'message': 'Pass is not valid.'})
                
            visitor = Visitor.query.filter_by(name=qr_pass.visitor_name).first()
            if not visitor:
                visitor = Visitor(name=qr_pass.visitor_name, mobile=qr_pass.mobile or '0000000000')
                db.session.add(visitor)
                db.session.commit()
                
            entry = VisitorEntry(
                visitor_id=visitor.id,
                visitor_type=qr_pass.pass_type,
                purpose=qr_pass.purpose,
                resident_id=qr_pass.resident_id,
                flat_id=qr_pass.resident.flat_id,
                tower_id=qr_pass.resident.tower_id,
                cluster_id=qr_pass.resident.cluster_id,
                security_guard_id=current_user.id,
                status='Checked In',
                remarks=qr_pass.remarks,
                pass_id=qr_pass.id,
                entry_gate=request.form.get('entry_gate', 'Main Gate')
            )
            db.session.add(entry)
            qr_pass.status = 'Approved'
            db.session.commit()
            
            parking_msg = ""
            if visitor.vehicle_number:
                p_slot = allocate_parking_for_entry(entry, visitor.vehicle_number)
                if p_slot:
                    parking_msg = f" Assigned Parking: {p_slot.slot_number}."
                else:
                    parking_msg = " No Visitor Parking Available."
                    
            log_vms_audit(entry.id, "Pass Checked In", f"Validated Pass: {code}")
            return jsonify({'success': True, 'message': f"Verified Pass for {qr_pass.visitor_name}! Checked In.{parking_msg}"})

    # 2. Search OTP Pass (legacy table)
    otp_pass = VisitorOTPPass.query.filter_by(otp_code=code).first()
    if otp_pass:
        # Check Cancelled/Revoked status
        if otp_pass.status == 'Cancelled':
            return jsonify({'success': False, 'message': 'Pass has been cancelled.'})
            
        # Check Expiry
        if otp_pass.status == 'Expired' or otp_pass.expiry_time < now_utc:
            if otp_pass.status != 'Expired':
                otp_pass.status = 'Expired'
                db.session.commit()
            return jsonify({'success': False, 'message': 'Pass has expired.'})
            
        is_multiple = (otp_pass.pass_type == 'Multiple')
        
        if is_multiple:
            if today < otp_pass.visit_date:
                return jsonify({'success': False, 'message': f"Pass is not active yet. Valid from {otp_pass.visit_date}."})
            if otp_pass.status not in ['Pending', 'Approved']:
                return jsonify({'success': False, 'message': 'Pass is not active.'})
                
            active_entry = VisitorEntry.query.filter_by(
                pass_id=otp_pass.id,
                status='Checked In'
            ).order_by(VisitorEntry.entry_time.desc()).first()
            
            if active_entry:
                # Check Out
                exit_time = datetime.now(UTC).replace(tzinfo=None)
                duration = 0
                if active_entry.entry_time:
                    duration = round((exit_time - active_entry.entry_time).total_seconds() / 60)
                
                exit_record = VisitorExit(
                    visitor_entry_id=active_entry.id,
                    exit_time=exit_time,
                    exit_gate=request.form.get('entry_gate') or request.form.get('exit_gate') or 'Main Gate',
                    remarks='Checked out via Multiple Entry scan (OTP)',
                    duration_mins=duration
                )
                db.session.add(exit_record)
                active_entry.status = 'Checked Out'
                db.session.commit()
                
                log_vms_audit(active_entry.id, "Pass Checked Out", f"Validated OTP Pass: {code}")
                return jsonify({'success': True, 'message': f"Verified OTP Pass for {otp_pass.visitor_name}! Checked Out."})
                
            else:
                # Check In
                visitor = Visitor.query.filter_by(name=otp_pass.visitor_name).first()
                if not visitor:
                    visitor = Visitor(name=otp_pass.visitor_name, mobile=otp_pass.mobile or '0000000000')
                    db.session.add(visitor)
                    db.session.commit()
                    
                entry = VisitorEntry(
                    visitor_id=visitor.id,
                    visitor_type=otp_pass.pass_type,
                    purpose=otp_pass.purpose,
                    resident_id=otp_pass.resident_id,
                    flat_id=otp_pass.resident.flat_id,
                    tower_id=otp_pass.resident.tower_id,
                    cluster_id=otp_pass.resident.cluster_id,
                    security_guard_id=current_user.id,
                    status='Checked In',
                    remarks=otp_pass.remarks,
                    pass_id=otp_pass.id,
                    entry_gate=request.form.get('entry_gate', 'Main Gate')
                )
                db.session.add(entry)
                db.session.commit()
                
                parking_msg = ""
                if visitor.vehicle_number:
                    p_slot = allocate_parking_for_entry(entry, visitor.vehicle_number)
                    if p_slot:
                        parking_msg = f" Assigned Parking: {p_slot.slot_number}."
                    else:
                        parking_msg = " No Visitor Parking Available."
                        
                log_vms_audit(entry.id, "Pass Checked In", f"Validated OTP Pass: {code}")
                return jsonify({'success': True, 'message': f"Verified OTP Pass for {otp_pass.visitor_name}! Checked In.{parking_msg}"})
                
        else:
            if otp_pass.visit_date != today:
                return jsonify({'success': False, 'message': f"Pass date mismatch. Expected {otp_pass.visit_date}."})
            if otp_pass.status == 'Approved':
                return jsonify({'success': False, 'message': 'Pass has already been used.'})
            if otp_pass.status != 'Pending':
                return jsonify({'success': False, 'message': 'Pass is not valid.'})
                
            visitor = Visitor.query.filter_by(name=otp_pass.visitor_name).first()
            if not visitor:
                visitor = Visitor(name=otp_pass.visitor_name, mobile=otp_pass.mobile or '0000000000')
                db.session.add(visitor)
                db.session.commit()
                
            entry = VisitorEntry(
                visitor_id=visitor.id,
                visitor_type=otp_pass.pass_type,
                purpose=otp_pass.purpose,
                resident_id=otp_pass.resident_id,
                flat_id=otp_pass.resident.flat_id,
                tower_id=otp_pass.resident.tower_id,
                cluster_id=otp_pass.resident.cluster_id,
                security_guard_id=current_user.id,
                status='Checked In',
                remarks=otp_pass.remarks,
                pass_id=otp_pass.id,
                entry_gate=request.form.get('entry_gate', 'Main Gate')
            )
            db.session.add(entry)
            otp_pass.status = 'Approved'
            db.session.commit()
            
            parking_msg = ""
            if visitor.vehicle_number:
                p_slot = allocate_parking_for_entry(entry, visitor.vehicle_number)
                if p_slot:
                    parking_msg = f" Assigned Parking: {p_slot.slot_number}."
                else:
                    parking_msg = " No Visitor Parking Available."
                    
            log_vms_audit(entry.id, "Pass Checked In", f"Validated OTP Pass: {code}")
            return jsonify({'success': True, 'message': f"Verified OTP Pass for {otp_pass.visitor_name}! Checked In.{parking_msg}"})
        
    return jsonify({'success': False, 'message': 'Invalid pass code or already validated.'})

# API 6: Secure Time-Bound Public View Pass (Direct Access for Intended Visitor)
@visitor_bp.route('/pass/<secure_token>', methods=['GET'])
def view_public_pass(secure_token):
    token = decrypt_pass_token(secure_token)
    if not token:
        abort(404)
        
    qr_pass = VisitorQRPass.query.filter_by(qr_code_token=token).first()
    if not qr_pass:
        abort(404)
        
    # Check expiry time / status
    now_utc = datetime.now(UTC).replace(tzinfo=None)
    is_expired = qr_pass.expiry_time < now_utc or qr_pass.status in ['Expired', 'Cancelled']
    
    if is_expired and qr_pass.status == 'Pending':
        qr_pass.status = 'Expired'
        db.session.commit()
        
    # Mask host details to preserve privacy
    raw_host_name = qr_pass.resident.name if qr_pass.resident else "Resident"
    masked_host_name = mask_name(raw_host_name)
    
    return render_template('visitor/public_pass.html',
                           pass_obj=qr_pass,
                           is_expired=is_expired,
                           masked_host_name=masked_host_name,
                           secure_token=secure_token)


@visitor_bp.route('/api/resident/logs', methods=['GET'])
@csrf.exempt
@login_required
@roles_required('SUPER ADMIN', 'admin', 'users')
def api_resident_logs():
    if current_user.role == 'users' and not current_user.resident:
        return jsonify({'success': False, 'logs': []})
        
    query = VisitorEntry.query
    if current_user.role == 'users':
        query = query.filter_by(resident_id=current_user.resident.id)
    
    entries = query.order_by(VisitorEntry.entry_time.desc()).limit(50).all()
    logs = []
    for e in entries:
        logs.append({
            'id': e.id,
            'visitor_name': e.visitor.name if e.visitor else 'N/A',
            'visitor_mobile': e.visitor.mobile if e.visitor else 'N/A',
            'visitor_type': e.visitor_type or 'N/A',
            'purpose': e.purpose or 'N/A',
            'entry_time': e.entry_time.isoformat() if e.entry_time else None,
            'exit_time': e.exit_time.isoformat() if e.exit_time else None,
            'status': e.status,
            'resident_action': e.resident_action or 'N/A',
            'photo_url': e.visitor.photo_url if e.visitor else None
        })
    return jsonify({'success': True, 'logs': logs})
