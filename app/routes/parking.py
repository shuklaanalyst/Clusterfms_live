from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify, send_file, make_response, g
from flask_login import login_required, current_user
from app.models import db, Resident, Visitor, VisitorEntry, VisitorExit, User, ParkingSlot, ParkingTransaction, ParkingSetting, Cluster, Tower, Flat, ParkingZone
from app.routes.visitor import roles_required, get_system_timezone
from app import csrf
from sqlalchemy import or_, func
from datetime import datetime, timedelta, time
import json
import io
import pytz
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from reportlab.lib.pagesizes import letter
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib import colors

parking_bp = Blueprint('parking', __name__, url_prefix='/parking')

def get_parking_setting(key, default=''):
    setting = ParkingSetting.query.filter_by(key=key).first()
    return setting.value if setting else default

def set_parking_setting(key, value):
    setting = ParkingSetting.query.filter_by(key=key).first()
    if not setting:
        setting = ParkingSetting(key=key, value=str(value))
        db.session.add(setting)
    else:
        setting.value = str(value)
    db.session.commit()

# --- Helpers for time localizations ---
def to_local_time(dt):
    if not dt:
        return ''
    try:
        tz = pytz.timezone(get_system_timezone())
        local_dt = dt.replace(tzinfo=pytz.utc).astimezone(tz)
        return local_dt.strftime('%d %b %Y, %I:%M %p')
    except Exception:
        return dt.strftime('%d %b %Y, %I:%M %p')

# --- 1. Live Dashboard & Interactive Map ---
@parking_bp.route('/dashboard', methods=['GET'])
@login_required
@roles_required('SUPER ADMIN', 'admin', 'Security Guard')
def dashboard():
    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)
    query = ParkingSlot.query
    if tenant_id:
        query = query.filter_by(tenant_id=tenant_id)
    slots = query.all()
    
    # Calculate counters
    total_slots = len(slots)
    occupied_slots = sum(1 for s in slots if s.status == 'Occupied')
    available_slots = sum(1 for s in slots if s.status == 'Available')
    blocked_slots = sum(1 for s in slots if s.status == 'Blocked')
    reserved_slots = sum(1 for s in slots if s.status == 'Reserved')
    
    # Split by resident vs visitor parking
    resident_total = sum(1 for s in slots if s.parking_type == 'Resident')
    resident_occupied = sum(1 for s in slots if s.parking_type == 'Resident' and s.status == 'Occupied')
    resident_available = resident_total - resident_occupied
    
    visitor_total = sum(1 for s in slots if s.parking_type == 'Visitor')
    visitor_occupied = sum(1 for s in slots if s.parking_type == 'Visitor' and s.status == 'Occupied')
    visitor_available = visitor_total - visitor_occupied
    
    # Overnight parking
    tz = pytz.timezone(get_system_timezone())
    now_local = datetime.now(pytz.utc).astimezone(tz)
    # Overnight vehicles (Checked in before 11 PM yesterday, still inside)
    yesterday_11pm_local = tz.localize(datetime.combine(now_local.date() - timedelta(days=1), time(23, 0)))
    yesterday_11pm_utc = yesterday_11pm_local.astimezone(pytz.utc).replace(tzinfo=None)
    overnight_count = ParkingTransaction.query.filter(
        ParkingTransaction.status == 'Active',
        ParkingTransaction.entry_time < yesterday_11pm_utc
    ).count()
    
    # Today's stats
    today_start_local = tz.localize(datetime.combine(now_local.date(), time.min))
    today_start_utc = today_start_local.astimezone(pytz.utc).replace(tzinfo=None)
    
    today_entries = VisitorEntry.query.join(VisitorEntry.visitor).filter(
        VisitorEntry.entry_time >= today_start_utc,
        Visitor.vehicle_number.isnot(None),
        Visitor.vehicle_number != '',
        ~Visitor.vehicle_number.in_(['NA', 'na', 'Na', 'nA'])
    ).count()
    
    today_exits = VisitorExit.query.join(VisitorEntry, VisitorExit.visitor_entry_id == VisitorEntry.id)\
                                  .join(Visitor, VisitorEntry.visitor_id == Visitor.id)\
                                  .filter(
                                      VisitorExit.exit_time >= today_start_utc,
                                      Visitor.vehicle_number.isnot(None),
                                      Visitor.vehicle_number != '',
                                      ~Visitor.vehicle_number.in_(['NA', 'na', 'Na', 'nA'])
                                  ).count()
    
    # Group slots by Floor
    floors = {}
    for s in slots:
        fl = s.floor or 'Open'
        # Standardize B1/P1 to P1, and Open Area/Open Parking to Open
        if fl.upper() in ['B1', 'P1']:
            fl = 'P1'
        elif fl.upper() in ['OPEN', 'OPEN AREA', 'OPEN_AREA', 'OPEN PARKING']:
            fl = 'Open'
            
        if fl not in floors:
            floors[fl] = []
        floors[fl].append(s)
        
    # Sort floors logically in sequence: Open, LG, UG, P1, P2, ..., P20
    floor_order = {
        'Open': 0,
        'LG': 1,
        'UG': 2,
    }
    for i in range(1, 21):
        floor_order[f'P{i}'] = 2 + i
    sorted_floors = {}
    ordered_keys = sorted(floors.keys(), key=lambda x: floor_order.get(x, 99))
    for f_name in ordered_keys:
        sorted_floors[f_name] = sorted(floors[f_name], key=lambda x: (0 if x.status == 'Available' else 1, x.slot_number))
        
    # Generate Alerts
    alerts = []
    # 1. Parking Full Alert
    if available_slots == 0 and total_slots > 0:
        alerts.append({'type': 'danger', 'msg': 'Parking is completely FULL!'})
    if visitor_available == 0 and visitor_total > 0:
        alerts.append({'type': 'warning', 'msg': 'Visitor parking is FULL!'})
        
    # 2. Overstay Alert (> 4 hours for visitors)
    four_hours_ago = datetime.utcnow() - timedelta(hours=4)
    overstay_txs = ParkingTransaction.query.filter(
        ParkingTransaction.status == 'Active',
        ParkingTransaction.user_type == 'Visitor',
        ParkingTransaction.entry_time < four_hours_ago
    ).all()
    for tx in overstay_txs:
        alerts.append({
            'type': 'warning',
            'msg': f"Visitor vehicle {tx.vehicle_number} has exceeded 4-hour limit (Entered: {to_local_time(tx.entry_time)})."
        })
        
    # 3. Duplicate Vehicle Alert (Same vehicle checked in twice actively)
    dup_q = db.session.query(ParkingTransaction.vehicle_number).filter(ParkingTransaction.status == 'Active').group_by(ParkingTransaction.vehicle_number).having(func.count(ParkingTransaction.id) > 1).all()
    for dup in dup_q:
        alerts.append({
            'type': 'danger',
            'msg': f"Duplicate Active Parking Alert! Vehicle {dup[0]} is checked-in multiple times."
        })

    res = make_response(render_template('parking/dashboard.html',
                            total_slots=total_slots,
                            occupied_slots=occupied_slots,
                            available_slots=available_slots,
                            blocked_slots=blocked_slots,
                            reserved_slots=reserved_slots,
                            resident_total=resident_total,
                            resident_occupied=resident_occupied,
                            resident_available=resident_available,
                            visitor_total=visitor_total,
                            visitor_occupied=visitor_occupied,
                            visitor_available=visitor_available,
                            overnight_count=overnight_count,
                            today_entries=today_entries,
                            today_exits=today_exits,
                            floors=sorted_floors,
                            alerts=alerts))
    res.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
    return res


@parking_bp.route('/api/live-status', methods=['GET'])
@login_required
@roles_required('SUPER ADMIN', 'admin', 'Security Guard', 'users')
def live_status():
    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)
    query = ParkingSlot.query
    if tenant_id:
        query = query.filter_by(tenant_id=tenant_id)
    slots = query.all()
    
    # Calculate counters
    total_slots = len(slots)
    occupied_slots = sum(1 for s in slots if s.status == 'Occupied')
    available_slots = sum(1 for s in slots if s.status == 'Available')
    
    # Split by resident vs visitor parking
    resident_total = sum(1 for s in slots if s.parking_type == 'Resident')
    resident_occupied = sum(1 for s in slots if s.parking_type == 'Resident' and s.status == 'Occupied')
    resident_available = resident_total - resident_occupied
    
    visitor_total = sum(1 for s in slots if s.parking_type == 'Visitor')
    visitor_occupied = sum(1 for s in slots if s.parking_type == 'Visitor' and s.status == 'Occupied')
    visitor_available = visitor_total - visitor_occupied
    
    # Overnight parking
    tz = pytz.timezone(get_system_timezone())
    now_local = datetime.now(pytz.utc).astimezone(tz)
    yesterday_11pm_local = tz.localize(datetime.combine(now_local.date() - timedelta(days=1), time(23, 0)))
    yesterday_11pm_utc = yesterday_11pm_local.astimezone(pytz.utc).replace(tzinfo=None)
    overnight_count = ParkingTransaction.query.filter(
        ParkingTransaction.status == 'Active',
        ParkingTransaction.entry_time < yesterday_11pm_utc
    ).count()
    
    # Today's stats
    today_start_local = tz.localize(datetime.combine(now_local.date(), time.min))
    today_start_utc = today_start_local.astimezone(pytz.utc).replace(tzinfo=None)
    
    today_entries = VisitorEntry.query.join(VisitorEntry.visitor).filter(
        VisitorEntry.entry_time >= today_start_utc,
        Visitor.vehicle_number.isnot(None),
        Visitor.vehicle_number != '',
        ~Visitor.vehicle_number.in_(['NA', 'na', 'Na', 'nA'])
    ).count()
    
    today_exits = VisitorExit.query.join(VisitorEntry, VisitorExit.visitor_entry_id == VisitorEntry.id)\
                                  .join(Visitor, VisitorEntry.visitor_id == Visitor.id)\
                                  .filter(
                                      VisitorExit.exit_time >= today_start_utc,
                                      Visitor.vehicle_number.isnot(None),
                                      Visitor.vehicle_number != '',
                                      ~Visitor.vehicle_number.in_(['NA', 'na', 'Na', 'nA'])
                                  ).count()
    
    # Generate Alerts
    alerts = []
    if available_slots == 0 and total_slots > 0:
        alerts.append({'type': 'danger', 'msg': 'Parking is completely FULL!'})
    if visitor_available == 0 and visitor_total > 0:
        alerts.append({'type': 'warning', 'msg': 'Visitor parking is FULL!'})
        
    four_hours_ago = datetime.utcnow() - timedelta(hours=4)
    overstay_txs = ParkingTransaction.query.filter(
        ParkingTransaction.status == 'Active',
        ParkingTransaction.user_type == 'Visitor',
        ParkingTransaction.entry_time < four_hours_ago
    ).all()
    for tx in overstay_txs:
        alerts.append({
            'type': 'warning',
            'msg': f"Visitor vehicle {tx.vehicle_number} has exceeded 4-hour limit (Entered: {to_local_time(tx.entry_time)})."
        })
        
    dup_q = db.session.query(ParkingTransaction.vehicle_number).filter(ParkingTransaction.status == 'Active').group_by(ParkingTransaction.vehicle_number).having(func.count(ParkingTransaction.id) > 1).all()
    for dup in dup_q:
        alerts.append({
            'type': 'danger',
            'msg': f"Duplicate Active Parking Alert! Vehicle {dup[0]} is checked-in multiple times."
        })

    # Prepare slot list
    slots_data = [{
        'id': s.id,
        'slot_number': s.slot_number,
        'floor': s.floor or 'Open',
        'parking_type': s.parking_type,
        'status': s.status,
        'ownership_type': s.ownership_type or 'Own'
    } for s in slots]
    
    return jsonify({
        'total_slots': total_slots,
        'occupied_slots': occupied_slots,
        'available_slots': available_slots,
        'resident_total': resident_total,
        'resident_occupied': resident_occupied,
        'resident_available': resident_available,
        'visitor_total': visitor_total,
        'visitor_occupied': visitor_occupied,
        'visitor_available': visitor_available,
        'overnight_count': overnight_count,
        'today_entries': today_entries,
        'today_exits': today_exits,
        'alerts': alerts,
        'slots': slots_data
    })


@parking_bp.route('/slot/details/<int:slot_id>', methods=['GET'])
@login_required
@roles_required('SUPER ADMIN', 'admin', 'Security Guard')
def slot_details(slot_id):
    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)
    query = ParkingSlot.query
    if tenant_id:
        query = query.filter_by(tenant_id=tenant_id)
    slot = query.filter_by(id=slot_id).first_or_404()
    active_tx = ParkingTransaction.query.filter_by(slot_id=slot.id, status='Active').first()
    
    assigned_vehicle = slot.assigned_vehicle_number or 'NA'

    details = {
        'slot_number': slot.slot_number,
        'floor': slot.floor,
        'zone': slot.zone or 'None',
        'parking_type': slot.parking_type,
        'status': slot.status,
        'ownership_type': slot.ownership_type or 'Own',
        'assigned_to': slot.resident.name if slot.resident else 'None',
        'assigned_vehicle': assigned_vehicle if assigned_vehicle != 'MH12AB1234' else 'NA',
        'is_occupied': active_tx is not None
    }
    
    if active_tx:
        details['vehicle_number'] = active_tx.vehicle_number
        details['vehicle_type'] = active_tx.vehicle_type or 'N/A'
        details['entry_time'] = to_local_time(active_tx.entry_time)
        details['user_type'] = active_tx.user_type
        
        # Calculate duration
        dur_mins = int((datetime.utcnow() - active_tx.entry_time).total_seconds() / 60)
        details['duration'] = f"{dur_mins // 60}h {dur_mins % 60}m"
        
        if active_tx.user_type == 'Resident' and active_tx.resident:
            details['owner'] = active_tx.resident.name
            details['location'] = f"Flat {active_tx.resident.flat.flat_number} ({active_tx.resident.tower.name})"
        elif active_tx.user_type == 'Visitor' and active_tx.visitor_entry:
            ve = active_tx.visitor_entry
            details['owner'] = f"Visitor: {ve.visitor.name}"
            details['location'] = f"Host: {ve.resident.name} (Flat {ve.flat.flat_number})"
        else:
            details['owner'] = 'Unknown / Guest'
            details['location'] = 'N/A'
            
    return jsonify(details)


@parking_bp.route('/api/resident-vehicle/<int:resident_id>', methods=['GET'])
@login_required
def get_resident_vehicle(resident_id):
    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)
    query = Resident.query
    if tenant_id:
        query = query.filter_by(tenant_id=tenant_id)
    resident = query.filter_by(id=resident_id).first_or_404()
    vehs = resident.get_vehicle_details_list()
    number = ''
    if vehs:
        primary = vehs[0]
        num = primary.get('number', '').strip()
        t = primary.get('type', '').strip()
        
        # Standard vehicle types that shouldn't be treated as numbers
        std_types = {'CAR', 'SUV', 'SEDAN', 'HATCHBACK', 'BIKE', 'SCOOTER', '2 WHEELER', '4 WHEELER', 'EV', 'NA', 'NONE', ''}
        
        if num and num.upper() != 'NA':
            number = num
        elif t and t.upper() not in std_types:
            number = t
        else:
            number = num or t or 'NA'
            
    return jsonify({'vehicle_number': number})


# --- 2. Parking Slot Master ---
@parking_bp.route('/slots', methods=['GET', 'POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def slots():
    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)
    if request.method == 'POST':
        slot_num = request.form.get('slot_number', '').strip().upper()
        floor = request.form.get('floor', '').strip().upper()
        zone = request.form.get('zone', '').strip().upper() or None
        parking_type = request.form.get('parking_type', 'Resident')
        status = request.form.get('status', 'Available')
        resident_id = request.form.get('resident_id')
        veh_num = request.form.get('assigned_vehicle_number', '').strip().upper()
        ownership_type = request.form.get('ownership_type', 'Own').strip()
        cluster_id = request.form.get('cluster_id') or None
        if cluster_id:
            cluster_id = int(cluster_id)
        
        if resident_id:
            res_query = Resident.query
            if tenant_id:
                res_query = res_query.filter_by(tenant_id=tenant_id)
            resident = res_query.filter_by(id=int(resident_id)).first()
            if resident:
                vehs = resident.get_vehicle_details_list()
                if vehs:
                    primary = vehs[0]
                    num = primary.get('number', '').strip()
                    t = primary.get('type', '').strip()
                    std_types = {'CAR', 'SUV', 'SEDAN', 'HATCHBACK', 'BIKE', 'SCOOTER', '2 WHEELER', '4 WHEELER', 'EV', 'NA', 'NONE', ''}
                    if num and num.upper() != 'NA':
                        veh_num = num.upper()
                    elif t and t.upper() not in std_types:
                        veh_num = t.upper()
                    else:
                        veh_num = (num or t or 'NA').upper()
                    
        if not slot_num or not floor or not veh_num:
            flash("Slot Number, Floor and Assigned Vehicle Number are required.", "danger")
            return redirect(url_for('parking.slots'))
            
        # Check duplicate
        exist_query = ParkingSlot.query.filter_by(slot_number=slot_num)
        if tenant_id:
            exist_query = exist_query.filter_by(tenant_id=tenant_id)
        exist = exist_query.first()
        if exist:
            flash(f"Slot number '{slot_num}' already exists.", "danger")
            return redirect(url_for('parking.slots'))
            
        monthly_rent = None
        if ownership_type in ['Rent from Resident', 'Rent from Apex']:
            monthly_rent_str = request.form.get('monthly_rent', '').strip()
            if monthly_rent_str:
                try:
                    monthly_rent = float(monthly_rent_str)
                except ValueError:
                    monthly_rent = None

        slot = ParkingSlot(
            slot_number=slot_num,
            floor=floor,
            zone=zone,
            parking_type=parking_type,
            status=status,
            assigned_resident_id=int(resident_id) if resident_id else None,
            cluster_id=cluster_id,
            assigned_vehicle_number=veh_num,
            assigned_date=datetime.utcnow() if resident_id else None,
            ownership_type=ownership_type,
            monthly_rent=monthly_rent,
            tenant_id=tenant_id
        )
        db.session.add(slot)
        db.session.commit()
        flash(f"Parking Slot '{slot_num}' added successfully!", "success")
        return redirect(url_for('parking.slots'))
        
    slots_query = ParkingSlot.query
    residents_query = Resident.query.filter_by(status='Active')
    zones_query = ParkingZone.query.filter_by(status='Active').order_by(ParkingZone.name)
    clusters_query = Cluster.query.filter_by(status='Active').order_by(Cluster.name)
    if tenant_id:
        slots_query = slots_query.filter_by(tenant_id=tenant_id)
        residents_query = residents_query.filter_by(tenant_id=tenant_id)
        zones_query = zones_query.filter_by(tenant_id=tenant_id)
        clusters_query = clusters_query.filter_by(tenant_id=tenant_id)
        
    slots_list = slots_query.all()
    residents = residents_query.all()
    zones = zones_query.all()
    clusters = clusters_query.all()
    res = make_response(render_template('parking/slots.html', slots=slots_list, residents=residents, zones=zones, clusters=clusters))
    res.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
    return res


@parking_bp.route('/slots/api/data', methods=['GET'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def slots_api_data():
    from flask_wtf.csrf import generate_csrf
    import traceback
    
    try:
        tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)
        draw = request.args.get('draw', 1, type=int)
        start = request.args.get('start', 0, type=int)
        length = request.args.get('length', 10, type=int)
        search_value = request.args.get('search[value]', '').strip()

        log_path = 'C:/Users/Ranish Ravi Shukla/.gemini/antigravity-ide/brain/9c2cc568-5c9f-49fa-b4d2-5dc9e3eba1bf/slots_api_log.txt'
        with open(log_path, 'a') as f:
            f.write(f"Incoming: search_value='{search_value}', draw={draw}, start={start}, length={length}\n")

        query = ParkingSlot.query
        if tenant_id:
            query = query.filter_by(tenant_id=tenant_id)

        # Search filter
        if search_value:
            search_pattern = f'%{search_value}%'
            # Find resident IDs that match the search value (joining Flat and Tower)
            res_q = Resident.query
            if tenant_id:
                res_q = res_q.filter_by(tenant_id=tenant_id)
            matching_resident_ids = [r.id for r in res_q.outerjoin(Flat, Resident.flat_id == Flat.id) \
                                                       .outerjoin(Tower, Resident.tower_id == Tower.id) \
                                                       .filter(
                                                           or_(
                                                               Resident.name.ilike(search_pattern),
                                                               Resident.vehicle_details.ilike(search_pattern),
                                                               Flat.flat_number.ilike(search_pattern),
                                                               Tower.name.ilike(search_pattern)
                                                           )
                                                       ).all()]
            
            # Find cluster IDs that match the search value
            cluster_q = Cluster.query
            if tenant_id:
                cluster_q = cluster_q.filter_by(tenant_id=tenant_id)
            matching_cluster_ids = [c.id for c in cluster_q.filter(Cluster.name.ilike(search_pattern)).all()]
            
            # Filter the main query using these IDs
            or_conditions = [
                ParkingSlot.slot_number.ilike(search_pattern),
                ParkingSlot.floor.ilike(search_pattern),
                ParkingSlot.zone.ilike(search_pattern),
                ParkingSlot.parking_type.ilike(search_pattern),
                ParkingSlot.status.ilike(search_pattern),
                ParkingSlot.ownership_type.ilike(search_pattern),
                ParkingSlot._assigned_vehicle_number.ilike(search_pattern)
            ]
            if matching_resident_ids:
                or_conditions.append(ParkingSlot.assigned_resident_id.in_(matching_resident_ids))
            if matching_cluster_ids:
                or_conditions.append(ParkingSlot.cluster_id.in_(matching_cluster_ids))
                
            query = query.filter(or_(*or_conditions))

        # Sorting
        order_col_idx = request.args.get('order[0][column]', 0, type=int)
        order_dir = request.args.get('order[0][dir]', 'asc')
        
        col_map = {
            0: ParkingSlot.slot_number,
            2: ParkingSlot.floor,
            3: ParkingSlot.parking_type,
            7: ParkingSlot.ownership_type,
            8: ParkingSlot.monthly_rent,
            9: ParkingSlot.status,
        }
        sort_col = col_map.get(order_col_idx, ParkingSlot.slot_number)
        if order_dir == 'asc':
            query = query.order_by(sort_col.asc())
        else:
            query = query.order_by(sort_col.desc())

        total_records = ParkingSlot.query.filter_by(tenant_id=tenant_id).count() if tenant_id else ParkingSlot.query.count()
        filtered_count = query.count()

        # Pagination
        slots_list = query.offset(start).limit(length).all()

        # Data transformation
        csrf_token = generate_csrf()
        data = []
        for s in slots_list:
            # Category badge
            cat = f'<span class="badge bg-light text-dark border">{s.parking_type}</span>'
            
            # Resident name and Flat number split
            if s.resident:
                res_cell = f'<span class="fw-bold text-primary">{s.resident.name}</span>'
                flat_cell = f'<span class="fw-bold text-dark">Flat {s.resident.flat.flat_number}</span>'
            else:
                res_cell = '<span class="text-muted">-</span>'
                flat_cell = '<span class="text-muted">-</span>'
                
            # Ownership
            own_type = 'Owner' if (s.ownership_type == 'Own' or not s.ownership_type) else s.ownership_type
            own_cell = f'<span class="badge bg-light text-dark border">{own_type}</span>'
            
            # Rent
            rent_cell = f'₹{s.monthly_rent:.2f}' if s.monthly_rent is not None else '-'
            
            # Status
            if s.status == 'Available':
                st_cell = '<span class="badge bg-success-subtle text-success border-0">Available</span>'
            elif s.status == 'Occupied':
                st_cell = '<span class="badge bg-danger-subtle text-danger border-0">Occupied</span>'
            elif s.status == 'Reserved':
                st_cell = '<span class="badge bg-primary-subtle text-primary border-0">Reserved</span>'
            else:
                st_cell = '<span class="badge bg-secondary-subtle text-secondary border-0">Blocked</span>'
                
            # Cluster
            cluster_cell = f'<span class="badge bg-light text-dark border">{s.cluster.name}</span>' if s.cluster else '<span class="text-muted">-</span>'

            # Actions HTML - safe escaping and rendering
            dyn_vehicle = s.assigned_vehicle_number or ''
            
            res_name_esc = s.resident.name.replace("'", "\\'").replace('"', '\\"') if s.resident else 'None'
            res_flat_esc = f"Flat {s.resident.flat.flat_number} ({s.resident.cluster.name}, {s.resident.tower.name})".replace("'", "\\'").replace('"', '\\"') if s.resident else ''
            slot_num_esc = s.slot_number.replace("'", "\\'").replace('"', '\\"')
            floor_esc = s.floor.replace("'", "\\'").replace('"', '\\"')
            zone_esc = (s.zone or '').replace("'", "\\'").replace('"', '\\"')
            ptype_esc = s.parking_type.replace("'", "\\'").replace('"', '\\"')
            status_esc = s.status.replace("'", "\\'").replace('"', '\\"')
            veh_esc = dyn_vehicle.replace("'", "\\'").replace('"', '\\"')
            own_esc = (s.ownership_type or 'Own').replace("'", "\\'").replace('"', '\\"')
            cluster_esc = (s.cluster.name or '').replace("'", "\\'").replace('"', '\\"') if s.cluster else ''
            rent_val = str(s.monthly_rent) if s.monthly_rent is not None else ''

            actions = f"""
                <div class="d-flex justify-content-end gap-1">
                    <button type="button" class="btn btn-outline-info btn-sm py-1 px-2 d-flex align-items-center justify-content-center" style="border-radius: 6px;" title="View Details" onclick="openViewModal('{slot_num_esc}', '{floor_esc}', '{zone_esc}', '{ptype_esc}', '{status_esc}', '{res_name_esc}', '{res_flat_esc}', '{veh_esc}', '{cluster_esc}')">
                        <i class="fa-solid fa-eye"></i>
                    </button>
                    <button type="button" class="btn btn-outline-secondary btn-sm py-1 px-2 d-flex align-items-center justify-content-center" style="border-radius: 6px;" onclick="openEditModal('{s.id}', '{slot_num_esc}', '{floor_esc}', '{zone_esc}', '{ptype_esc}', '{status_esc}', '{s.assigned_resident_id or ""}', '{veh_esc}', '{own_esc}', '{s.cluster_id or ""}', '{rent_val}')">
                        <i class="fa-solid fa-pen-to-square"></i>
                    </button>
                    <form method="POST" action="/parking/slot/delete/{s.id}" onsubmit="return confirm('Are you sure you want to delete slot {slot_num_esc}?');" style="display:inline;">
                        <input type="hidden" name="csrf_token" value="{csrf_token}">
                        <button type="submit" class="btn btn-outline-danger btn-sm py-1 px-2 d-flex align-items-center justify-content-center" style="border-radius: 6px;">
                            <i class="fa-solid fa-trash-can"></i>
                        </button>
                    </form>
                </div>
            """
            
            data.append([
                f'<span class="fw-bold text-dark">{s.slot_number}</span>',
                cluster_cell,
                f"{s.floor} - {s.zone}" if (s.zone and s.zone != s.floor) else s.floor,
                cat,
                res_cell,
                flat_cell,
                f"<code>{dyn_vehicle}</code>" if dyn_vehicle else '-',
                own_cell,
                rent_cell,
                st_cell,
                actions
            ])

        return jsonify({
            'draw': draw,
            'recordsTotal': total_records,
            'recordsFiltered': filtered_count,
            'data': data
        })
    except Exception as e:
        from flask import current_app
        log_path = os.path.join(current_app.root_path, '..', 'diagnostics', 'error_log.txt')
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        with open(log_path, 'w') as f:
            f.write(traceback.format_exc())
        return jsonify({
            'draw': 1,
            'recordsTotal': 0,
            'recordsFiltered': 0,
            'data': [],
            'error': str(e)
        }), 500


@parking_bp.route('/slot/edit/<int:id>', methods=['POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def edit_slot(id):
    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)
    slot_query = ParkingSlot.query
    if tenant_id:
        slot_query = slot_query.filter_by(tenant_id=tenant_id)
    slot = slot_query.filter_by(id=id).first_or_404()
    
    slot_num = request.form.get('slot_number', '').strip().upper()
    if not slot_num:
        flash("Slot Number is required.", "danger")
        return redirect(url_for('parking.slots'))
        
    if slot_num != slot.slot_number:
        exist_query = ParkingSlot.query.filter_by(slot_number=slot_num)
        if tenant_id:
            exist_query = exist_query.filter_by(tenant_id=tenant_id)
        exist = exist_query.first()
        if exist:
            flash(f"Slot number '{slot_num}' already exists.", "danger")
            return redirect(url_for('parking.slots'))
        slot.slot_number = slot_num
        
    slot.floor = request.form.get('floor', '').strip().upper()
    slot.zone = request.form.get('zone', '').strip().upper() or None
    slot.parking_type = request.form.get('parking_type', 'Resident')
    slot.status = request.form.get('status', 'Available')
    slot.ownership_type = request.form.get('ownership_type', 'Own').strip()
    
    monthly_rent = None
    if slot.ownership_type in ['Rent from Resident', 'Rent from Apex']:
        monthly_rent_str = request.form.get('monthly_rent', '').strip()
        if monthly_rent_str:
            try:
                monthly_rent = float(monthly_rent_str)
            except ValueError:
                monthly_rent = None
    slot.monthly_rent = monthly_rent
    cluster_id = request.form.get('cluster_id') or None
    slot.cluster_id = int(cluster_id) if cluster_id else None
    
    res_id = request.form.get('resident_id')
    slot.assigned_resident_id = int(res_id) if res_id else None
    
    veh_num = request.form.get('assigned_vehicle_number', '').strip().upper()
    if res_id:
        res_query = Resident.query
        if tenant_id:
            res_query = res_query.filter_by(tenant_id=tenant_id)
        resident = res_query.filter_by(id=int(res_id)).first()
        if resident:
            vehs = resident.get_vehicle_details_list()
            if vehs:
                primary = vehs[0]
                num = primary.get('number', '').strip()
                t = primary.get('type', '').strip()
                std_types = {'CAR', 'SUV', 'SEDAN', 'HATCHBACK', 'BIKE', 'SCOOTER', '2 WHEELER', '4 WHEELER', 'EV', 'NA', 'NONE', ''}
                if num and num.upper() != 'NA':
                    veh_num = num.upper()
                elif t and t.upper() not in std_types:
                    veh_num = t.upper()
                else:
                    veh_num = (num or t or 'NA').upper()

    if not veh_num:
        flash("Assigned Vehicle Number is required.", "danger")
        return redirect(url_for('parking.slots'))
    slot.assigned_vehicle_number = veh_num
    
    if slot.assigned_resident_id and not slot.assigned_date:
        slot.assigned_date = datetime.utcnow()
        
    db.session.commit()
    flash(f"Parking Slot '{slot.slot_number}' updated successfully.", "success")
    return redirect(url_for('parking.slots'))


@parking_bp.route('/slot/delete/<int:id>', methods=['POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def delete_slot(id):
    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)
    slot_query = ParkingSlot.query
    if tenant_id:
        slot_query = slot_query.filter_by(tenant_id=tenant_id)
    slot = slot_query.filter_by(id=id).first_or_404()
    num = slot.slot_number
    db.session.delete(slot)
    db.session.commit()
    flash(f"Parking Slot '{num}' deleted successfully.", "success")
    return redirect(url_for('parking.slots'))


# --- 3. Parking Settings ---
@parking_bp.route('/settings', methods=['GET', 'POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def settings():
    if request.method == 'POST':
        set_parking_setting('vehicle_limit_per_flat', request.form.get('vehicle_limit_per_flat', '2'))
        set_parking_setting('visitor_slot_limit', request.form.get('visitor_slot_limit', '10'))
        set_parking_setting('overnight_parking_allowed', request.form.get('overnight_parking_allowed', 'Yes'))
        set_parking_setting('overnight_charge', request.form.get('overnight_charge', '100'))
        set_parking_setting('visitor_prefixes', request.form.get('visitor_prefixes', 'V,VIS'))
        
        flash("Parking configuration updated successfully.", "success")
        return redirect(url_for('parking.settings'))
        
    context = {
        'vehicle_limit_per_flat': get_parking_setting('vehicle_limit_per_flat', '2'),
        'visitor_slot_limit': get_parking_setting('visitor_slot_limit', '10'),
        'overnight_parking_allowed': get_parking_setting('overnight_parking_allowed', 'Yes'),
        'overnight_charge': get_parking_setting('overnight_charge', '100'),
        'visitor_prefixes': get_parking_setting('visitor_prefixes', 'V,VIS')
    }
    return render_template('parking/settings.html', settings=context)


# --- 4. Reports & Searches ---
@parking_bp.route('/reports', methods=['GET'])
@login_required
@roles_required('SUPER ADMIN', 'admin', 'Security Guard')
def reports():
    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)
    from app.routes.visitor import get_vms_setting
    clusters_query = Cluster.query.filter_by(status='Active')
    towers_query = Tower.query.filter_by(status='Active')
    if tenant_id:
        clusters_query = clusters_query.filter_by(tenant_id=tenant_id)
        towers_query = towers_query.filter_by(tenant_id=tenant_id)
    clusters = clusters_query.all()
    towers = towers_query.all()
    categories = json.loads(get_vms_setting('visitor_categories', '[]'))
    return render_template('parking/reports.html',
                           clusters=clusters,
                           towers=towers,
                           categories=categories)


@parking_bp.route('/reports/api/data', methods=['GET'])
@login_required
@roles_required('SUPER ADMIN', 'admin', 'Security Guard')
def reports_api_data():
    from sqlalchemy.orm import joinedload

    # DataTables server-side parameters
    draw = request.args.get('draw', 1, type=int)
    start = request.args.get('start', 0, type=int)
    length = request.args.get('length', 10, type=int)
    search_value = request.args.get('search[value]', '').strip()

    # Sidebar filters
    start_date_str = request.args.get('start_date')
    end_date_str = request.args.get('end_date')
    tower_id = request.args.get('tower_id')
    cluster_id = request.args.get('cluster_id')
    user_type = request.args.get('user_type')
    status_filter = request.args.get('status')

    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)
    # Base query — same as visitor report but filtered to exclude NA vehicle numbers
    query = VisitorEntry.query.join(VisitorEntry.visitor).filter(
        Visitor.vehicle_number.isnot(None),
        Visitor.vehicle_number != '',
        ~Visitor.vehicle_number.in_(['NA', 'na', 'Na', 'nA'])
    )
    if tenant_id:
        query = query.filter(VisitorEntry.tenant_id == tenant_id)
    query = query.options(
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
    if user_type:
        query = query.filter(VisitorEntry.visitor_type == user_type)
    if status_filter:
        query = query.filter(VisitorEntry.status == status_filter)

    # Global search
    if search_value:
        search_pattern = f'%{search_value}%'
        query = query.filter(
            or_(
                Visitor.name.ilike(search_pattern),
                Visitor.mobile.ilike(search_pattern),
                Visitor.vehicle_number.ilike(search_pattern),
                VisitorEntry.visitor_type.ilike(search_pattern),
                VisitorEntry.purpose.ilike(search_pattern),
                VisitorEntry.status.ilike(search_pattern),
            )
        )

    # Total records (with NA filter applied)
    total_records_query = VisitorEntry.query.join(VisitorEntry.visitor).filter(
        Visitor.vehicle_number.isnot(None),
        Visitor.vehicle_number != '',
        ~Visitor.vehicle_number.in_(['NA', 'na', 'Na', 'nA'])
    )
    if tenant_id:
        total_records_query = total_records_query.filter(VisitorEntry.tenant_id == tenant_id)
    total_records = total_records_query.count()
    filtered_count = query.count()

    # Sorting
    default_col = 7 if current_user.role == 'SUPER ADMIN' else 6
    order_col_idx = request.args.get('order[0][column]', str(default_col), type=int)
    order_dir = request.args.get('order[0][dir]', 'desc')
    if current_user.role == 'SUPER ADMIN':
        order_col_idx = order_col_idx - 1
    col_map = {
        0: Visitor.name,
        1: Visitor.vehicle_number,
        2: VisitorEntry.visitor_type,
        3: VisitorEntry.purpose,
        6: VisitorEntry.entry_time,
        9: VisitorEntry.status,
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

    # Build response rows — identical to visitor report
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
        if vtype == 'Delivery':
            cat_cell = '<span class="badge bg-warning-subtle text-warning border px-2 py-0.5 rounded-pill"><i class="fa-solid fa-truck me-1"></i>Delivery</span>'
        elif vtype == 'Service Provider':
            cat_cell = '<span class="badge bg-info-subtle text-info border px-2 py-0.5 rounded-pill"><i class="fa-solid fa-screwdriver-wrench me-1"></i>Service</span>'
        elif vtype == 'Emergency':
            cat_cell = '<span class="badge bg-danger-subtle text-danger border px-2 py-0.5 rounded-pill"><i class="fa-solid fa-triangle-exclamation me-1"></i>Emergency</span>'
        else:
            cat_cell = f'<span class="badge bg-light text-dark border px-2 py-0.5 rounded-pill">{vtype}</span>'

        # Tower-Flat
        tower_name = e.tower.name if e.tower else 'N/A'
        flat_num = e.flat.flat_number if e.flat else 'N/A'
        tf_cell = f'<span class="fw-bold">{tower_name}</span> - {flat_num}'

        # Resident
        res_name = e.resident.name if e.resident else 'N/A'

        # Exit time + Duration
        if exit_rec:
            exit_str = to_local_time(exit_rec.exit_time)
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
        tx = e.parking_transactions[0] if e.parking_transactions else None
        rent = f"₹{tx.slot.monthly_rent:.2f}" if (tx and tx.slot and tx.slot.monthly_rent is not None) else '-'

        data.append([
            visitor_cell,
            veh_cell,
            cat_cell,
            e.purpose or 'N/A',
            tf_cell,
            res_name,
            to_local_time(e.entry_time),
            exit_str,
            dur_str,
            rent,
            st_cell,
            e.id,
        ])

    return jsonify({
        'draw': draw,
        'recordsTotal': total_records,
        'recordsFiltered': filtered_count,
        'data': data,
    })


@parking_bp.route('/reports/export/<format_type>', methods=['GET'])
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
    
    query = VisitorEntry.query.join(VisitorEntry.visitor).filter(
        Visitor.vehicle_number.isnot(None),
        Visitor.vehicle_number != '',
        ~Visitor.vehicle_number.in_(['NA', 'na', 'Na', 'nA'])
    )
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
        import csv
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(['Entry ID', 'Visitor Name', 'Mobile', 'Vehicle Number', 'Visitor Type', 'Purpose', 'Tower', 'Flat', 'Resident Name', 'Check-In', 'Check-Out', 'Duration (Mins)', 'Status', 'Monthly Rent (INR)'])
        
        for e in entries:
            exit_time = e.exit_record.exit_time.strftime('%Y-%m-%d %H:%M') if e.exit_record else 'N/A'
            duration = e.exit_record.duration_mins if e.exit_record else 'N/A'
            tx = e.parking_transactions[0] if e.parking_transactions else None
            rent = f"{tx.slot.monthly_rent:.2f}" if (tx and tx.slot and tx.slot.monthly_rent is not None) else '0.00'
            writer.writerow([
                e.id,
                e.visitor.name,
                e.visitor.mobile,
                e.visitor.vehicle_number or 'N/A',
                e.visitor_type,
                e.purpose or 'N/A',
                e.tower.name if e.tower else 'N/A',
                e.flat.flat_number if e.flat else 'N/A',
                e.resident.name if e.resident else 'N/A',
                e.entry_time.strftime('%Y-%m-%d %H:%M') if e.entry_time else 'N/A',
                exit_time,
                duration,
                e.status,
                rent
            ])
            
        return current_app.response_class(
            output.getvalue(),
            mimetype='text/csv',
            headers={"Content-disposition": "attachment; filename=parking_report.csv"}
        )
        
    flash("Export format not supported.", "danger")
    return redirect(url_for('parking.reports'))


# --- 5. Parking Analytics ---
@parking_bp.route('/analytics', methods=['GET'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def analytics():
    # Fetch slots for distribution stats
    slots = ParkingSlot.query.all()
    total = len(slots)
    
    # Types distribution
    types = {'Resident': 0, 'Visitor': 0, 'EV': 0}
    for s in slots:
        types[s.parking_type] = types.get(s.parking_type, 0) + 1
        
    # Status distribution
    statuses = {'Available': 0, 'Occupied': 0, 'Reserved': 0, 'Blocked': 0}
    for s in slots:
        statuses[s.status] = statuses.get(s.status, 0) + 1
        
    # Check-ins by hour (last 30 days)
    thirty_days_ago = datetime.utcnow() - timedelta(days=30)
    txs = ParkingTransaction.query.filter(ParkingTransaction.entry_time >= thirty_days_ago).all()
    
    hourly_counts = [0] * 24
    for t in txs:
        # Convert UTC entry time to local timezone hour
        try:
            tz = pytz.timezone(get_system_timezone())
            local_entry = t.entry_time.replace(tzinfo=pytz.utc).astimezone(tz)
            hour = local_entry.hour
            hourly_counts[hour] += 1
        except Exception:
            hourly_counts[t.entry_time.hour] += 1
            
    return render_template('parking/analytics.html',
                           total=total,
                           type_labels=list(types.keys()),
                           type_data=list(types.values()),
                           status_labels=list(statuses.keys()),
                           status_data=list(statuses.values()),
                           hourly_counts=hourly_counts)


@parking_bp.route('/slots/template', methods=['GET'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def download_slot_template():
    wb = openpyxl.Workbook()
    
    # Sheet 1: Parking Slots
    ws1 = wb.active
    ws1.title = "Parking Slots"
    headers = [
        "Slot Number *",
        "Floor Level *",
        "Zone",
        "Category *",
        "Status",
        "Type of Parking",
        "Resident Name",
        "Tower Name",
        "Flat Number",
        "Assigned Vehicle Number *"
    ]
    ws1.append(headers)
    
    # Add sample row
    ws1.append([
        "P1-001",
        "P1",
        "P1-A",
        "Resident",
        "Available",
        "Own",
        "John Doe",
        "Tower A",
        "101",
        "MH12AB1234"
    ])
    
    # Style columns
    for col in ws1.columns:
        max_len = max(len(str(cell.value or '')) for cell in col)
        col_letter = openpyxl.utils.get_column_letter(col[0].column)
        ws1.column_dimensions[col_letter].width = max(max_len + 3, 15)
        
    # Sheet 2: Instructions
    ws2 = wb.create_sheet(title="Instructions")
    ws2.column_dimensions['A'].width = 25
    ws2.column_dimensions['B'].width = 80
    
    ws2.append(["Field Name", "Description & Validation Rules"])
    ws2.append(["Slot Number *", "Mandatory. Unique identifier for the slot. E.g. P1-001, UG-V01"])
    ws2.append(["Floor Level *", "Mandatory. Must be P1, P2...P20, LG, UG, or Open"])
    ws2.append(["Zone*", "Zone name ( LG , UG , P1 , Open)"])
    ws2.append(["Category *", "Mandatory. Must be Resident, Visitor, EV, or Reserved"])
    ws2.append(["Status", ". Must be Available, Reserved, or Blocked (Defaults to Available)"])
    ws2.append(["Type of Parking", ". Optional. Must be Own, Rent from Resident, or Rent from Apex (Defaults to Own)"])
    ws2.append(["Resident Name", ". Exact name of the resident from Resident Master if assigning the slot"])
    ws2.append(["Tower Name", ". Exact Tower name (required if assigning to resident)"])
    ws2.append(["Flat Number", ". Exact Flat number (required if assigning to resident)"])
    ws2.append(["Assigned Vehicle Number *", "Mandatory. Policy Rule: If a Resident is assigned, the vehicle number must EXACTLY MATCH the Vehicle Details available in the Resident Master (or use NA where applicable)"])
    
    # Save to memory stream
    out = io.BytesIO()
    wb.save(out)
    out.seek(0)
    
    return send_file(
        out,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name="parking_slots_template.xlsx"
    )


@parking_bp.route('/slots/upload', methods=['POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def upload_slots_excel():
    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)
    if 'excel_file' not in request.files:
        flash("No file part", "danger")
        return redirect(url_for('parking.slots'))
        
    file = request.files['excel_file']
    if file.filename == '':
        flash("No selected file", "danger")
        return redirect(url_for('parking.slots'))
        
    if not (file.filename.endswith('.xlsx') or file.filename.endswith('.xls')):
        flash("Invalid file format. Please upload an Excel (.xlsx or .xls) file.", "danger")
        return redirect(url_for('parking.slots'))
        
    try:
        wb = openpyxl.load_workbook(file)
        ws = wb["Parking Slots"] if "Parking Slots" in wb.sheetnames else wb.active
        
        # Check headers
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            flash("Excel sheet is empty.", "danger")
            return redirect(url_for('parking.slots'))
            
        headers = [str(h).strip().lower().replace('*', '').strip() for h in rows[0] if h is not None]
        required_headers = ["slot number", "floor level", "category", "assigned vehicle number"]
        for req in required_headers:
            if req not in headers:
                flash(f"Missing required header/column: '{req.title()}'", "danger")
                return redirect(url_for('parking.slots'))
                
        # Map header names to indices
        header_indices = {str(h).strip().lower().replace('*', '').strip(): i for i, h in enumerate(rows[0]) if h is not None}
        
        success_count = 0
        skipped_count = 0
        warnings = []
        
        for row_idx, row in enumerate(rows[1:], start=2):
            # Skip completely empty rows
            if not any(row):
                continue
                
            def get_val(col_name):
                clean_name = col_name.lower().replace('*', '').strip()
                idx = header_indices.get(clean_name)
                if idx is not None and idx < len(row):
                    val = row[idx]
                    return str(val).strip() if val is not None else ''
                return ''
                
            slot_num = get_val("Slot Number").upper()
            floor = get_val("Floor Level").upper()
            zone = get_val("Zone") or None
            category = get_val("Category")
            status = get_val("Status") or "Available"
            ownership_type = get_val("Type of Parking") or "Own"
            if ownership_type not in ["Own", "Rent from Resident", "Rent from Apex"]:
                ownership_type = "Own"
            res_name = get_val("Resident Name")
            tower_name = get_val("Tower Name")
            flat_number = get_val("Flat Number")
            veh_num = get_val("Assigned Vehicle Number").upper()
            
            if not slot_num or not floor or not category or not veh_num:
                skipped_count += 1
                warnings.append(f"Row {row_idx}: Skipped due to missing mandatory fields (Slot Number, Floor, Category, or Vehicle Number).")
                continue
                
            # Check duplicate slot number in DB
            exist_query = ParkingSlot.query.filter_by(slot_number=slot_num)
            if tenant_id:
                exist_query = exist_query.filter_by(tenant_id=tenant_id)
            exist = exist_query.first()
            if exist:
                skipped_count += 1
                warnings.append(f"Row {row_idx}: Skipped because slot '{slot_num}' already exists.")
                continue
                
            # Verify category & status choices
            category = category.title()
            if category not in ['Resident', 'Visitor', 'EV', 'Reserved']:
                skipped_count += 1
                warnings.append(f"Row {row_idx}: Skipped due to invalid category '{category}'. Must be Resident, Visitor, EV, or Reserved.")
                continue
                
            status = status.strip().title()
            if status not in ['Available', 'Reserved', 'Blocked']:
                status = 'Available'
                
            # Find resident if specified
            resident = None
            if res_name or flat_number or tower_name:
                if not (res_name and flat_number and tower_name):
                    skipped_count += 1
                    warnings.append(f"Row {row_idx}: Resident assignment failed. Resident Name, Tower Name, and Flat Number must all be provided together.")
                    continue
                    
                # Find Tower
                tower_query = Tower.query.filter(func.lower(Tower.name) == tower_name.lower().strip())
                if tenant_id:
                    tower_query = tower_query.filter(Tower.tenant_id == tenant_id)
                tower = tower_query.first()
                if not tower:
                    skipped_count += 1
                    warnings.append(f"Row {row_idx}: Skipped because Tower '{tower_name}' was not found in Master Data.")
                    continue
                    
                # Find Flat
                flat_query = Flat.query.filter(func.lower(Flat.flat_number) == flat_number.lower().strip(), Flat.tower_id == tower.id)
                if tenant_id:
                    flat_query = flat_query.filter(Flat.tenant_id == tenant_id)
                flat = flat_query.first()
                if not flat:
                    skipped_count += 1
                    warnings.append(f"Row {row_idx}: Skipped because Flat '{flat_number}' in '{tower_name}' was not found in Master Data.")
                    continue
                    
                # Find Resident
                res_query = Resident.query.filter(func.lower(Resident.name) == res_name.lower().strip(), Resident.flat_id == flat.id)
                if tenant_id:
                    res_query = res_query.filter(Resident.tenant_id == tenant_id)
                resident = res_query.first()
                if not resident:
                    skipped_count += 1
                    warnings.append(f"Row {row_idx}: Skipped because Resident '{res_name}' was not found in Flat '{flat_number}' of '{tower_name}'.")
                    continue
                    
            # Enforce vehicle number policy
            if resident:
                vehs = resident.get_vehicle_details_list()
                valid_veh_nums = []
                for v in vehs:
                    n = v.get('number', '').strip().upper()
                    t = v.get('type', '').strip().upper()
                    if n: valid_veh_nums.append(n)
                    if t: valid_veh_nums.append(t)
                    
                if veh_num not in valid_veh_nums and veh_num != 'NA':
                    skipped_count += 1
                    warnings.append(f"Row {row_idx}: Skipped. Vehicle number '{veh_num}' does not match any vehicle registered under resident '{res_name}' in Flat '{flat_number}'.")
                    continue
                    
            # Create Parking Slot
            slot = ParkingSlot(
                slot_number=slot_num,
                floor=floor,
                zone=zone,
                parking_type=category,
                status=status,
                assigned_resident_id=resident.id if resident else None,
                assigned_vehicle_number=veh_num,
                assigned_date=datetime.utcnow() if resident else None,
                ownership_type=ownership_type,
                tenant_id=tenant_id
            )
            db.session.add(slot)
            success_count += 1
            
        db.session.commit()
        
        if success_count > 0:
            flash(f"Successfully imported {success_count} parking slots!", "success")
        if skipped_count > 0:
            flash(f"Skipped {skipped_count} rows. See warnings for details.", "warning")
        for w in warnings:
            flash(w, "warning")
            
    except Exception as e:
        db.session.rollback()
        flash(f"Failed to process Excel file: {str(e)}", "danger")
        
    return redirect(url_for('parking.slots'))


# --- Resident Parking Dashboard Routes ---

@parking_bp.route('/resident-dashboard', methods=['GET'])
@login_required
def resident_dashboard():
    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)
    
    # 1. Fetch all slots for this tenant
    query = ParkingSlot.query
    if tenant_id:
        query = query.filter_by(tenant_id=tenant_id)
    all_slots = query.all()
    
    # 2. Filter map slots to only include Available - Rent from Apex/Resident
    map_slots = [
        s for s in all_slots
        if s.status == 'Available' and s.ownership_type in ('Rent from Apex', 'Rent from Resident')
    ]
    
    # 3. Calculate counters
    avail_apex = sum(1 for s in all_slots if s.status == 'Available' and s.ownership_type == 'Rent from Apex')
    avail_resident = sum(1 for s in all_slots if s.status == 'Available' and s.ownership_type == 'Rent from Resident')
    
    # 4. Fetch my slots and my vehicles (if logged-in resident has a profile)
    my_slots = []
    my_vehicles = []
    if current_user.resident:
        my_slots = [s for s in all_slots if s.assigned_resident_id == current_user.resident.id]
        my_vehicles = current_user.resident.get_vehicle_details_list()
        
    # Group map slots by floor
    floors = {}
    for s in map_slots:
        fl = s.floor or 'Open'
        if fl.upper() in ['B1', 'P1']:
            fl = 'P1'
        elif fl.upper() in ['OPEN', 'OPEN AREA', 'OPEN_AREA', 'OPEN PARKING']:
            fl = 'Open'
            
        if fl not in floors:
            floors[fl] = []
        floors[fl].append(s)
        
    # Sort floors logically: Open, LG, UG, P1, P2, ...
    floor_order = {
        'Open': 0,
        'LG': 1,
        'UG': 2,
    }
    for i in range(1, 21):
        floor_order[f'P{i}'] = 2 + i
    sorted_floors = {}
    ordered_keys = sorted(floors.keys(), key=lambda x: floor_order.get(x, 99))
    for f_name in ordered_keys:
        sorted_floors[f_name] = sorted(floors[f_name], key=lambda x: x.slot_number)
        
    return render_template(
        'parking/resident_dashboard.html',
        floors=sorted_floors,
        avail_apex=avail_apex,
        avail_resident=avail_resident,
        my_slots=my_slots,
        my_vehicles=my_vehicles,
        my_slots_count=len(my_slots),
        my_vehicles_count=len(my_vehicles)
    )

@parking_bp.route('/resident/slot/details/<int:slot_id>', methods=['GET'])
@login_required
def resident_slot_details(slot_id):
    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)
    query = ParkingSlot.query
    if tenant_id:
        query = query.filter_by(tenant_id=tenant_id)
    slot = query.filter_by(id=slot_id).first_or_404()
    
    # Resolve owner's mobile
    from app.models import Tenant
    tenant = Tenant.query.execution_options(skip_tenant_filter=True).get(tenant_id) if tenant_id else None
    
    owner_mobile = 'None'
    if slot.ownership_type == 'Rent from Resident' and slot.resident:
        owner_mobile = slot.resident.mobile or 'None'
    elif slot.ownership_type == 'Rent from Apex' and tenant:
        owner_mobile = tenant.mobile or 'None'
    
    details = {
        'id': slot.id,
        'slot_number': slot.slot_number,
        'floor': slot.floor,
        'zone': slot.zone or 'None',
        'parking_type': slot.parking_type,
        'status': slot.status,
        'ownership_type': slot.ownership_type or 'Own',
        'assigned_to': slot.resident.name if slot.resident else 'None',
        'assigned_vehicle': slot.assigned_vehicle_number or 'NA',
        'owner_mobile': owner_mobile
    }
    return jsonify(details)


@parking_bp.route('/resident/request-rent/<int:slot_id>', methods=['POST'])
@csrf.exempt
@login_required
def request_rent(slot_id):
    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)
    query = ParkingSlot.query
    if tenant_id:
        query = query.filter_by(tenant_id=tenant_id)
    slot = query.filter_by(id=slot_id).first_or_404()
    
    if slot.status != 'Available' or slot.ownership_type not in ('Rent from Apex', 'Rent from Resident'):
        return jsonify({'success': False, 'message': 'This slot is not available for rent.'}), 400
        
    from app.models import Tenant
    tenant = Tenant.query.execution_options(skip_tenant_filter=True).get(tenant_id) if tenant_id else None
    
    # Resolve recipients
    recipients = []
    if slot.ownership_type == 'Rent from Resident' and slot.resident and slot.resident.email:
        recipients.append(slot.resident.email)
    if tenant and tenant.email:
        recipients.append(tenant.email)
    if not recipients:
        admin_user = User.query.filter_by(tenant_id=tenant_id, role='SUPER ADMIN').first()
        if admin_user:
            recipients.append(admin_user.email)
            
    if not recipients:
        # Fallback to system email to ensure email is sent and logged
        recipients.append('clusterfms@gmail.com')
        
    # Send a copy to the requesting user as well
    if current_user.email and current_user.email not in recipients:
        recipients.append(current_user.email)
        
    # Get user details for drafting
    user_name = current_user.username
    user_location = "-"
    user_mobile = "-"
    user_email = current_user.email or "-"
    
    if current_user.resident:
        user_name = current_user.resident.name
        user_mobile = current_user.resident.mobile or "-"
        flat_num = current_user.resident.flat.flat_number if current_user.resident.flat else "-"
        tower_name = current_user.resident.tower.name if current_user.resident.tower else "-"
        user_location = f"Tower {tower_name} / Flat {flat_num}"
        
    # Format email subject and body
    subject = f"Parking Slot Rental Request - Slot {slot.slot_number}"
    
    # Generate the draft HTML email
    html_body = f"""
    <div style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto; padding: 20px; border: 1px solid #e2e8f0; border-radius: 10px;">
        <h2 style="color: #0284c7; margin-bottom: 20px;">Parking Slot Rental Request</h2>
        <p>Dear Sir/Madam,</p>
        <p>I would like to request the parking slot below on rent, if available:</p>
        
        <table style="width: 100%; border-collapse: collapse; margin: 20px 0;">
            <tr style="border-bottom: 1px solid #e2e8f0; background-color: #f8fafc;">
                <td style="padding: 10px; font-weight: bold; color: #64748b; width: 40%;">Slot Number:</td>
                <td style="padding: 10px; color: #0f172a; font-weight: bold;">{slot.slot_number}</td>
            </tr>
            <tr style="border-bottom: 1px solid #e2e8f0;">
                <td style="padding: 10px; font-weight: bold; color: #64748b;">Floor Level:</td>
                <td style="padding: 10px; color: #0f172a;">{slot.floor}</td>
            </tr>
            <tr style="border-bottom: 1px solid #e2e8f0; background-color: #f8fafc;">
                <td style="padding: 10px; font-weight: bold; color: #64748b;">Zone:</td>
                <td style="padding: 10px; color: #0f172a;">{slot.zone or slot.floor}</td>
            </tr>
            <tr style="border-bottom: 1px solid #e2e8f0;">
                <td style="padding: 10px; font-weight: bold; color: #64748b;">Category:</td>
                <td style="padding: 10px; color: #0f172a;">{slot.parking_type}</td>
            </tr>
            <tr style="border-bottom: 1px solid #e2e8f0; background-color: #f8fafc;">
                <td style="padding: 10px; font-weight: bold; color: #64748b;">Status:</td>
                <td style="padding: 10px; color: #16a34a; font-weight: bold;">{slot.status}</td>
            </tr>
            <tr style="border-bottom: 1px solid #e2e8f0;">
                <td style="padding: 10px; font-weight: bold; color: #64748b;">Type of Parking:</td>
                <td style="padding: 10px; color: #0f172a;">{slot.ownership_type}</td>
            </tr>
            <tr style="border-bottom: 1px solid #e2e8f0; background-color: #f8fafc;">
                <td style="padding: 10px; font-weight: bold; color: #64748b;">Assigned Resident:</td>
                <td style="padding: 10px; color: #0f172a;">{slot.resident.name if slot.resident else 'None'}</td>
            </tr>
        </table>
        
        <p>Kindly let me know the rental terms, charges, and the process for allotment.</p>
        <p>Thank you.</p>
        
        <hr style="border: 0; border-top: 1px solid #e2e8f0; margin: 20px 0;">
        
        <p style="margin-bottom: 5px; color: #0f172a;">Regards,</p>
        <p style="font-weight: bold; color: #0f172a; margin-top: 0;">{user_name}</p>
        <p style="color: #64748b; font-size: 0.9rem; margin: 2px 0;">[{user_location}]</p>
        <p style="color: #64748b; font-size: 0.9rem; margin: 2px 0;">[{user_mobile}]</p>
        <p style="color: #64748b; font-size: 0.9rem; margin: 2px 0;">Email: {user_email}</p>
    </div>
    """
    
    from app.utils.email import send_system_email
    try:
        for recipient in recipients:
            send_system_email(recipient, subject, html_body, tenant_id=tenant_id)
        return jsonify({
            'success': True,
            'message': 'Rental request sent successfully!',
            'email_copy': user_email
        })
    except Exception as e:
        return jsonify({'success': False, 'message': f'Failed to send rental request email: {str(e)}'}), 500
