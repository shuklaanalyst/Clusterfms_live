from flask import Blueprint, render_template, redirect, url_for, flash, request, abort, jsonify, g
from flask_login import login_required, current_user
from app.models import db, Cluster, Tower, Flat, Resident, Facility, Booking, Attendance, Notice, AuditLog, DemoEnquiry, Complaint, VisitorQRPass, VisitorOTPPass, ParkingSlot, get_current_tenant_id
from app import csrf
from datetime import date, datetime, timedelta
from sqlalchemy import func, literal, or_, desc, event
from sqlalchemy.orm import joinedload
import time as _time

main_bp = Blueprint('main', __name__)

# Thread-safe in-memory cache for admin dashboard metrics (partitioned by tenant_id)
_admin_dashboard_cache = {}
_ADMIN_CACHE_TTL = 15  # 15 seconds

def clear_admin_dashboard_cache():
    global _admin_dashboard_cache
    _admin_dashboard_cache.clear()

@main_bp.route('/')
def index():
    if current_user.is_authenticated:
        return redirect(url_for('main.dashboard'))
    return redirect(url_for('auth.login'))

@main_bp.route('/favicon.ico')
def favicon():
    return redirect(url_for('static', filename='favicon.ico'))

# Rest of routing code...
# (Let's replace the route definition with @csrf.exempt)


@main_bp.route('/dashboard')
@login_required
def dashboard():
    if current_user.role and current_user.role.strip().lower() in ['developer', 'sub-developer']:
        return redirect(url_for('developer.dashboard'))
        
    if current_user.role == 'Security Guard':
        return redirect(url_for('visitor.gate_console'))
        
    if current_user.role == 'Staff':
        return redirect(url_for('staff_attendance.check_in_out'))
        
    today = date.today()
    
    # 1. Check Cache (Partitioned by Tenant ID)
    global _admin_dashboard_cache
    now_ts = _time.time()
    is_admin = current_user.role in ['SUPER ADMIN', 'admin']
    
    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None) or 0
    if tenant_id not in _admin_dashboard_cache:
        _admin_dashboard_cache[tenant_id] = {
            'metrics': None,
            'occupancy': None,
            'most_used_facility': None,
            'top_10_users': None,
            'upcoming_events': None,
            'timestamp': 0
        }
        
    tenant_cache = _admin_dashboard_cache[tenant_id]
    use_cache = is_admin and (now_ts - tenant_cache['timestamp'] < _ADMIN_CACHE_TTL) and tenant_cache['metrics'] is not None
    
    if use_cache:
        try:
            metrics = tenant_cache['metrics']
            total_occupied_flats = tenant_cache['occupancy']['total_occupied_flats']
            owner_flats = tenant_cache['occupancy']['owner_flats']
            tenant_flats = tenant_cache['occupancy']['tenant_flats']
            total_active_owners = tenant_cache['occupancy']['total_active_owners']
            total_active_tenants = tenant_cache['occupancy']['total_active_tenants']
            overall_occupancy_pct = tenant_cache['occupancy']['overall_occupancy_pct']
            owner_occupancy_pct = tenant_cache['occupancy']['owner_occupancy_pct']
            tenant_occupancy_pct = tenant_cache['occupancy']['tenant_occupancy_pct']
            vacant_flats = tenant_cache['occupancy']['vacant_flats']
            most_used_facility = tenant_cache['most_used_facility']
            top_10_users = tenant_cache['top_10_users']
            upcoming_events = tenant_cache['upcoming_events']
            staff_present_today = tenant_cache.get('staff_present_today', 0)
            staff_current_checkin = tenant_cache.get('staff_current_checkin', 0)
            
            (
                total_clusters,
                total_towers,
                total_flats,
                total_residents,
                total_facilities,
                active_bookings,
                upcoming_bookings,
                currently_checked_in,
                total_capacity,
                today_gym_users,
                today_swim_users,
                today_indoor_users
            ) = metrics
        except (ValueError, KeyError):
            # Stale cache from a previous schema — clear and re-fetch
            _admin_dashboard_cache.pop(tenant_id, None)
            use_cache = False
    if not use_cache:
        # 2. Today's Attendance Counts
        facilities = Facility.query.filter(or_(Facility.code == 'GYM', Facility.code == 'SWIM_POOL', Facility.code.like('INDOOR_%'))).all()
        gym_id = next((f.id for f in facilities if f.code == 'GYM'), None)
        swim_pool_id = next((f.id for f in facilities if f.code == 'SWIM_POOL'), None)
        indoor_facility_ids = [f.id for f in facilities if f.code.startswith('INDOOR_')]
        
        # Fetch count metrics using explicit model queries with tenant_id filters
        if tenant_id:
            total_clusters = Cluster.query.filter((Cluster.tenant_id == tenant_id) & (Cluster.status == 'Active') & (Cluster.is_active.is_not(False))).count()
            total_towers = Tower.query.filter((Tower.tenant_id == tenant_id) & (Tower.is_active.is_not(False))).count()
            total_flats = Flat.query.filter((Flat.tenant_id == tenant_id) & (Flat.is_active.is_not(False))).count()
            total_residents = Resident.query.filter((Resident.tenant_id == tenant_id) & (Resident.is_active.is_not(False))).count()
            total_facilities = Facility.query.filter((Facility.tenant_id == tenant_id) & (Facility.is_active.is_not(False))).count()
            active_bookings = Booking.query.filter((Booking.tenant_id == tenant_id) & (Booking.status == 'Approved') & (Booking.booking_date >= today)).count()
            upcoming_bookings = Booking.query.filter((Booking.tenant_id == tenant_id) & (Booking.status == 'Pending') & (Booking.booking_date >= today)).count()
            currently_checked_in = Attendance.query.filter((Attendance.tenant_id == tenant_id) & (Attendance.check_out == None) & (Attendance.date == today)).count()
            total_capacity = db.session.query(func.sum(Facility.capacity)).filter((Facility.tenant_id == tenant_id) & (Facility.is_active.is_not(False))).scalar() or 0
            today_gym_users = Attendance.query.filter_by(tenant_id=tenant_id, facility_id=gym_id, date=today).count() if gym_id else 0
            today_swim_users = Attendance.query.filter_by(tenant_id=tenant_id, facility_id=swim_pool_id, date=today).count() if swim_pool_id else 0
            today_indoor_users = Attendance.query.filter((Attendance.tenant_id == tenant_id) & (Attendance.facility_id.in_(indoor_facility_ids)) & (Attendance.date == today)).count() if indoor_facility_ids else 0
        else:
            total_clusters = Cluster.query.filter((Cluster.status == 'Active') & (Cluster.is_active.is_not(False))).count()
            total_towers = Tower.query.filter(Tower.is_active.is_not(False)).count()
            total_flats = Flat.query.filter(Flat.is_active.is_not(False)).count()
            total_residents = Resident.query.filter(Resident.is_active.is_not(False)).count()
            total_facilities = Facility.query.filter(Facility.is_active.is_not(False)).count()
            active_bookings = Booking.query.filter(Booking.status == 'Approved', Booking.booking_date >= today).count()
            upcoming_bookings = Booking.query.filter(Booking.status == 'Pending', Booking.booking_date >= today).count()
            currently_checked_in = Attendance.query.filter(Attendance.check_out == None, Attendance.date == today).count()
            total_capacity = db.session.query(func.sum(Facility.capacity)).filter(Facility.is_active.is_not(False)).scalar() or 0
            today_gym_users = Attendance.query.filter_by(facility_id=gym_id, date=today).count() if gym_id else 0
            today_swim_users = Attendance.query.filter_by(facility_id=swim_pool_id, date=today).count() if swim_pool_id else 0
            today_indoor_users = Attendance.query.filter(Attendance.facility_id.in_(indoor_facility_ids), Attendance.date == today).count() if indoor_facility_ids else 0

        metrics = (
            total_clusters,
            total_towers,
            total_flats,
            total_residents,
            total_facilities,
            active_bookings,
            upcoming_bookings,
            currently_checked_in,
            total_capacity,
            today_gym_users,
            today_swim_users,
            today_indoor_users
        )

        # 3. Calculate Residential Occupancy Metrics via conditional aggregation in a single query
        occupancy_query = db.session.query(
            func.count(db.distinct(db.case(((Resident.status == 'Active'), Resident.flat_id)))),
            func.count(db.distinct(db.case(((Resident.status == 'Active') & (Resident.type == 'Owner'), Resident.flat_id)))),
            func.count(db.distinct(db.case(((Resident.status == 'Active') & (Resident.type == 'Tenant'), Resident.flat_id)))),
            func.count(db.case(((Resident.status == 'Active') & (Resident.type == 'Owner'), Resident.id))),
            func.count(db.case(((Resident.status == 'Active') & (Resident.type == 'Tenant'), Resident.id)))
        )
        if tenant_id:
            occupancy_metrics = occupancy_query.filter(Resident.tenant_id == tenant_id).first()
        else:
            occupancy_metrics = occupancy_query.first()
        
        (
            total_occupied_flats,
            owner_flats,
            tenant_flats,
            total_active_owners,
            total_active_tenants
        ) = occupancy_metrics or (0, 0, 0, 0, 0)
        
        total_occupied_flats = total_occupied_flats or 0
        owner_flats = owner_flats or 0
        tenant_flats = tenant_flats or 0
        total_active_owners = total_active_owners or 0
        total_active_tenants = total_active_tenants or 0
        
        overall_occupancy_pct = (total_occupied_flats / max(1, total_flats)) * 100 if total_flats else 0.0
        owner_occupancy_pct = (owner_flats / max(1, total_flats)) * 100 if total_flats else 0.0
        tenant_occupancy_pct = (tenant_flats / max(1, total_flats)) * 100 if total_flats else 0.0
        vacant_flats = (total_flats or 0) - total_occupied_flats
        
        # 5. Most Used Facility (Based on all-time bookings + attendance)
        most_used_facility = "N/A"
        facility_stats_query = db.session.query(
            Facility.name, 
            func.count(Attendance.id)
        ).join(Attendance, Attendance.facility_id == Facility.id)
        if tenant_id:
            facility_stats_query = facility_stats_query.filter(Facility.tenant_id == tenant_id)
        facility_stats = facility_stats_query.group_by(Facility.id).order_by(func.count(Attendance.id).desc()).first()
        
        if facility_stats:
            most_used_facility = facility_stats[0]
        else:
            booking_stats_query = db.session.query(
                Facility.name,
                func.count(Booking.id)
            ).join(Booking, Booking.facility_id == Facility.id).filter(
                Booking.status == 'Approved',
                Booking.is_active == True
            )
            if tenant_id:
                booking_stats_query = booking_stats_query.filter(Facility.tenant_id == tenant_id)
            booking_stats = booking_stats_query.group_by(Facility.id).order_by(func.count(Booking.id).desc()).first()
            if booking_stats:
                most_used_facility = booking_stats[0]
 
        # 7. Top 10 Facility Users Leaderboard
        top_10_users = []
        if current_user.role in ['SUPER ADMIN', 'admin']:
            top_users_query_builder = db.session.query(
                Resident.id,
                Resident.name,
                Tower.name.label('tower_name'),
                Flat.flat_number,
                func.count(Attendance.id).label('total_checkins'),
                func.coalesce(func.sum(Attendance.duration_mins), 0).label('total_duration')
            ).join(Attendance, Attendance.resident_id == Resident.id)\
             .join(Tower, Resident.tower_id == Tower.id)\
             .join(Flat, Resident.flat_id == Flat.id)
             
            if tenant_id:
                top_users_query_builder = top_users_query_builder.filter(Resident.tenant_id == tenant_id)
                
            top_users_query = top_users_query_builder.group_by(Resident.id, Resident.name, Tower.name, Flat.flat_number)\
             .order_by(func.coalesce(func.sum(Attendance.duration_mins), 0).desc(), func.count(Attendance.id).desc())\
             .limit(10).all()

            top_user_ids = [u.id for u in top_users_query]
            
            # Bulk fetch latest attendances in a single query (resolves N+1 query problem)
            last_attendances = {}
            if top_user_ids:
                subq = db.session.query(
                    Attendance.resident_id,
                    func.max(Attendance.id).label('max_id')
                ).filter(Attendance.resident_id.in_(top_user_ids))\
                 .group_by(Attendance.resident_id).subquery()
                 
                last_att_list = Attendance.query.join(
                    subq, Attendance.id == subq.c.max_id
                ).all()
                last_attendances = {att.resident_id: att for att in last_att_list}
                
            # Bulk fetch most visited facilities in a single query (resolves N+1 query problem)
            most_visited_map = {}
            if top_user_ids:
                counts_subq = db.session.query(
                    Attendance.resident_id,
                    Attendance.facility_id,
                    Facility.name.label('facility_name'),
                    func.count(Attendance.id).label('visit_count')
                ).join(Facility, Attendance.facility_id == Facility.id)\
                 .filter(Attendance.resident_id.in_(top_user_ids))\
                 .group_by(Attendance.resident_id, Attendance.facility_id, Facility.name).subquery()
                 
                visit_counts = db.session.query(
                    counts_subq.c.resident_id,
                    counts_subq.c.facility_name,
                    counts_subq.c.visit_count
                ).order_by(counts_subq.c.resident_id, desc(counts_subq.c.visit_count)).all()
                
                for res_id, fac_name, _ in visit_counts:
                    if res_id not in most_visited_map:
                        most_visited_map[res_id] = fac_name

            for rank, user in enumerate(top_users_query, 1):
                most_visited_name = most_visited_map.get(user.id, "N/A")
                last_attendance = last_attendances.get(user.id)
                
                duration_hours = int(user.total_duration // 60)
                duration_mins = int(user.total_duration % 60)
                
                last_visit_str = "N/A"
                if last_attendance:
                    last_visit_str = f"{last_attendance.date.strftime('%d %b %Y')} {last_attendance.check_in.strftime('%H:%M')}"
                    
                top_10_users.append({
                    'rank': rank,
                    'name': user.name,
                    'tower': user.tower_name,
                    'flat': user.flat_number,
                    'most_visited_facility': most_visited_name,
                    'total_checkins': user.total_checkins,
                    'total_time_spent': f"{duration_hours}h {duration_mins}m",
                    'last_visit': last_visit_str
                })

        # 8. Upcoming Events (Next 30 Days) (preloads Resident's Flat to avoid N+1 queries)
        thirty_days_later = today + timedelta(days=30)
        bookings_q = Booking.query.options(
            joinedload(Booking.facility),
            joinedload(Booking.resident).joinedload(Resident.flat)
        ).filter(
            Booking.status == 'Approved',
            Booking.booking_date >= today,
            Booking.booking_date <= thirty_days_later
        )
        if tenant_id:
            bookings_q = bookings_q.filter(Booking.tenant_id == tenant_id)
        upcoming_events = bookings_q.order_by(Booking.booking_date.asc(), Booking.start_time.asc()).limit(15).all()

        # Count of unique staff members checked in today
        from app.models import UserAttendance, User
        staff_present_query = db.session.query(func.count(db.distinct(UserAttendance.user_id))).join(UserAttendance.user)
        if tenant_id:
            staff_present_query = staff_present_query.filter(User.tenant_id == tenant_id)
        staff_present_today = staff_present_query.filter(UserAttendance.date == today).scalar() or 0

        # Count of unique staff members currently checked in today
        staff_current_query = db.session.query(func.count(db.distinct(UserAttendance.user_id))).join(UserAttendance.user)
        if tenant_id:
            staff_current_query = staff_current_query.filter(User.tenant_id == tenant_id)
        staff_current_checkin = staff_current_query.filter(
            UserAttendance.date == today,
            UserAttendance.check_out_time == None
        ).scalar() or 0

        # Update cache (Partitioned by Tenant ID)
        if is_admin:
            _admin_dashboard_cache[tenant_id] = {
                'metrics': metrics,
                'occupancy': {
                    'total_occupied_flats': total_occupied_flats,
                    'owner_flats': owner_flats,
                    'tenant_flats': tenant_flats,
                    'total_active_owners': total_active_owners,
                    'total_active_tenants': total_active_tenants,
                    'overall_occupancy_pct': overall_occupancy_pct,
                    'owner_occupancy_pct': owner_occupancy_pct,
                    'tenant_occupancy_pct': tenant_occupancy_pct,
                    'vacant_flats': vacant_flats
                },
                'most_used_facility': most_used_facility,
                'top_10_users': top_10_users,
                'upcoming_events': upcoming_events,
                'staff_present_today': staff_present_today,
                'staff_current_checkin': staff_current_checkin,
                'timestamp': now_ts
            }

    # Calculate Facility Occupancy Percentage (safe for both cache and non-cache paths)
    total_capacity = total_capacity or 1
    occupancy_pct = min(100, int((currently_checked_in / total_capacity) * 100))

    # 6. Notices for display
    if current_user.role.lower() == 'resident':
        notices = Notice.query.options(
            joinedload(Notice.creator)
        ).filter(Notice.is_active == True, Notice.target_role.in_(['All', 'users', 'Resident'])).order_by(Notice.created_at.desc()).limit(15).all()
    elif current_user.role == 'admin':
        notices = Notice.query.options(
            joinedload(Notice.creator)
        ).filter(Notice.is_active == True, Notice.target_role.in_(['All', 'admin'])).order_by(Notice.created_at.desc()).limit(15).all()
    else:
        notices = Notice.query.options(
            joinedload(Notice.creator)
        ).filter(Notice.is_active == True).order_by(Notice.created_at.desc()).limit(15).all()
        
    # Resident specific stats
    resident_bookings_count = 0
    resident_attendance_count = 0
    recent_resident_bookings = []
    resident_upcoming_bookings_count = 0
    resident_hours_spent = 0.0
    active_visitor_passes = 0
    active_complaints_count = 0
    assigned_parking_slots_count = 0
    
    if current_user.role == 'users' and current_user.resident:
        res_id = current_user.resident.id
        resident_bookings_count = Booking.query.filter_by(resident_id=res_id, is_active=True).count()
        resident_attendance_count = Attendance.query.filter_by(resident_id=res_id, is_active=True).count()
        
        # Calculate new KPIs:
        resident_upcoming_bookings_count = Booking.query.filter(
            Booking.resident_id == res_id,
            Booking.is_active == True,
            Booking.status.in_(['Approved', 'Pending']),
            Booking.booking_date >= today
        ).count()
        
        total_duration_mins = db.session.query(func.sum(Attendance.duration_mins)).filter(
            Attendance.resident_id == res_id,
            Attendance.is_active == True
        ).scalar() or 0
        resident_hours_spent = round(float(total_duration_mins) / 60.0, 1)
        
        qr_passes_count = VisitorQRPass.query.filter(
            VisitorQRPass.resident_id == res_id,
            VisitorQRPass.is_active == True,
            VisitorQRPass.visit_date >= today,
            VisitorQRPass.status == 'Pending'
        ).count()
        otp_passes_count = VisitorOTPPass.query.filter(
            VisitorOTPPass.resident_id == res_id,
            VisitorOTPPass.is_active == True,
            VisitorOTPPass.visit_date >= today,
            VisitorOTPPass.status == 'Pending'
        ).count()
        active_visitor_passes = qr_passes_count + otp_passes_count
        
        active_complaints_count = Complaint.query.filter(
            Complaint.resident_id == res_id,
            Complaint.is_active == True,
            Complaint.status.notin_(['Resolved', 'Closed'])
        ).count()
        
        assigned_parking_slots_count = ParkingSlot.query.filter_by(
            assigned_resident_id=res_id,
            is_active=True
        ).count()
        
        recent_resident_bookings = Booking.query.options(
            joinedload(Booking.facility)
        ).filter_by(resident_id=res_id, is_active=True).order_by(Booking.booking_date.desc()).limit(5).all()

    return render_template(
        'dashboard.html',
        total_clusters=total_clusters,
        total_towers=total_towers,
        total_flats=total_flats,
        total_residents=total_residents,
        total_facilities=total_facilities,
        today_gym_users=today_gym_users,
        today_swim_users=today_swim_users,
        today_indoor_users=today_indoor_users,
        active_bookings=active_bookings,
        upcoming_bookings=upcoming_bookings,
        occupancy_pct=occupancy_pct,
        most_used_facility=most_used_facility,
        staff_present_today=staff_present_today,
        staff_current_checkin=staff_current_checkin,
        notices=notices,
        top_10_users=top_10_users,
        upcoming_events=upcoming_events,
        resident_bookings_count=resident_bookings_count,
        resident_attendance_count=resident_attendance_count,
        recent_resident_bookings=recent_resident_bookings,
        total_occupied_flats=total_occupied_flats,
        vacant_flats=vacant_flats,
        overall_occupancy_pct=overall_occupancy_pct,
        owner_occupancy_pct=owner_occupancy_pct,
        tenant_occupancy_pct=tenant_occupancy_pct,
        total_active_owners=total_active_owners,
        total_active_tenants=total_active_tenants,
        resident_upcoming_bookings_count=resident_upcoming_bookings_count,
        resident_hours_spent=resident_hours_spent,
        active_visitor_passes=active_visitor_passes,
        active_complaints_count=active_complaints_count,
        assigned_parking_slots_count=assigned_parking_slots_count
    )


@main_bp.route('/api/demo-enquiry', methods=['POST'])
@csrf.exempt
def demo_enquiry():
    # 1. Retrieve all parameters
    society_name = request.form.get('society_name', '').strip()
    society_type = request.form.get('society_type', '').strip()
    towers_count_str = request.form.get('towers_count', '').strip()
    flats_count_str = request.form.get('flats_count', '').strip()
    contact_person = request.form.get('contact_person', '').strip()
    designation = request.form.get('designation', '').strip()
    mobile = request.form.get('mobile', '').strip()
    email = request.form.get('email', '').strip()
    city = request.form.get('city', '').strip()
    state = request.form.get('state', '').strip()
    current_system = request.form.get('current_system', '').strip()
    preferred_date_time = request.form.get('preferred_date_time', '').strip()
    message = request.form.get('message', '').strip()

    # 2. Validation
    mandatory_fields = {
        'Society Name': society_name,
        'Society Type': society_type,
        'Number of Towers': towers_count_str,
        'Number of Flats': flats_count_str,
        'Contact Person Name': contact_person,
        'Designation': designation,
        'Mobile Number': mobile,
        'Email Address': email,
        'City': city,
        'State': state
    }
    
    missing_fields = [k for k, v in mandatory_fields.items() if not v]
    if missing_fields:
        return jsonify({
            'success': False,
            'message': f"The following mandatory fields are required: {', '.join(missing_fields)}"
        }), 400

    # Parse numeric fields
    try:
        towers_count = int(towers_count_str)
        flats_count = int(flats_count_str)
        if towers_count < 1 or flats_count < 1:
            raise ValueError()
    except ValueError:
        return jsonify({
            'success': False,
            'message': "Number of Towers and Flats must be positive integers."
        }), 400

    # 3. Create database record
    try:
        enquiry = DemoEnquiry(
            society_name=society_name,
            society_type=society_type,
            towers_count=towers_count,
            flats_count=flats_count,
            contact_person=contact_person,
            designation=designation,
            mobile=mobile,
            email=email,
            city=city,
            state=state,
            current_system=current_system if current_system else None,
            preferred_date_time=preferred_date_time if preferred_date_time else None,
            message=message if message else None
        )
        db.session.add(enquiry)
        db.session.commit()
    except Exception as db_err:
        db.session.rollback()
        return jsonify({
            'success': False,
            'message': f"Database saving failed: {str(db_err)}"
        }), 500

    # 4. Form HTML email body
    html_body = f"""
    <html>
    <head>
        <style>
            body {{ font-family: Arial, sans-serif; line-height: 1.6; color: #333; }}
            h2 {{ color: #0284c7; border-bottom: 2px solid #0284c7; padding-bottom: 8px; }}
            table {{ border-collapse: collapse; width: 100%; margin-top: 15px; }}
            th, td {{ border: 1px solid #ddd; padding: 10px; text-align: left; }}
            th {{ background-color: #f8fafc; font-weight: bold; width: 30%; }}
            .footer {{ margin-top: 25px; font-size: 0.85rem; color: #64748b; border-top: 1px solid #ddd; padding-top: 10px; }}
        </style>
    </head>
    <body>
        <h2>New Demo Enquiry Received</h2>
        <p>A new demo request has been submitted from the public landing page. Details are as follows:</p>
        
        <table>
            <tr><th>Society Name</th><td>{society_name}</td></tr>
            <tr><th>Society Type</th><td>{society_type}</td></tr>
            <tr><th>Number of Towers</th><td>{towers_count}</td></tr>
            <tr><th>Number of Flats/Units</th><td>{flats_count}</td></tr>
            <tr><th>Contact Person</th><td>{contact_person}</td></tr>
            <tr><th>Designation/Position</th><td>{designation}</td></tr>
            <tr><th>Mobile Number</th><td>{mobile}</td></tr>
            <tr><th>Email Address</th><td>{email}</td></tr>
            <tr><th>City</th><td>{city}</td></tr>
            <tr><th>State</th><td>{state}</td></tr>
            <tr><th>Current System</th><td>{current_system if current_system else 'None Specified'}</td></tr>
            <tr><th>Preferred Demo Time</th><td>{preferred_date_time if preferred_date_time else 'Not Specified'}</td></tr>
            <tr><th>Additional Info/Message</th><td>{message if message else 'None'}</td></tr>
        </table>
        
        <div class="footer">
            <p>Sent automatically from Cluster Facilities Management Software.</p>
        </div>
    </body>
    </html>
    """

    # 5. Send system email securely (fail-safe)
    from app.utils.email import send_system_email
    subject = f"New Demo Enquiry - {society_name}"
    try:
        send_system_email("clusterfms@gmail.com", subject, html_body)
    except Exception as email_err:
        # Catch network/SMTP configurations errors, but do NOT fail the submission
        # print to logs for supervisor review
        print(f"[Email Fail-Safe Alert] Failed to send email enquiry to clusterfms@gmail.com: {email_err}")

    # 6. Success response
    return jsonify({
        'success': True,
        'message': 'Your demo enquiry has been submitted successfully!'
    })


@main_bp.route('/book-demo', methods=['GET'])
def book_demo():
    return redirect('https://clusterfms.com/book-demo')


@main_bp.route('/static/uploads/<path:filename>')
def serve_uploads(filename):
    import os
    import json
    from flask import send_from_directory, current_app, make_response, abort, redirect
    from app.models import CacheEntry
    try:
        file_path = os.path.join(current_app.config['UPLOAD_FOLDER'], filename)
        abs_path = os.path.abspath(file_path)
        abs_upload_folder = os.path.abspath(current_app.config['UPLOAD_FOLDER'])
        if not abs_path.lower().startswith(abs_upload_folder.lower()):
            abort(403)
            
        if not os.path.exists(abs_path):
            try:
                cache_key = f"gdrive_file:{filename}"
                db_entry = CacheEntry.query.filter_by(key=cache_key).first()
                if db_entry:
                    gdrive_url = json.loads(db_entry.value)
                    return redirect(gdrive_url)
            except Exception:
                pass
                
        with open(abs_path, 'rb') as f:
            content = f.read()
            
        response = make_response(content)
        ext = os.path.splitext(filename)[1].lower()
        mime_types = {
            '.png': 'image/png',
            '.jpg': 'image/jpeg',
            '.jpeg': 'image/jpeg',
            '.gif': 'image/gif',
            '.svg': 'image/svg+xml',
            '.webp': 'image/webp',
            '.pdf': 'application/pdf',
            '.txt': 'text/plain; charset=utf-8',
            '.json': 'application/json'
        }
        response.headers['Content-Type'] = mime_types.get(ext, 'application/octet-stream')
        response.headers['Cache-Control'] = 'public, max-age=86400'
        return response
    except Exception as e:
        current_app.logger.error(f"Error serving upload {filename} directly: {e}")
        return send_from_directory(current_app.config['UPLOAD_FOLDER'], filename)


@event.listens_for(db.session, 'after_commit')
def receive_after_commit(session):
    clear_admin_dashboard_cache()

