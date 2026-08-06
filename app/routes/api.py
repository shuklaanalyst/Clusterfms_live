"""
Clubhouse Cluster FMS — Core API Blueprint

This file contains the core cascading select and analytics dashboard chart API endpoints.
All routes here require login session and return JSON responses.

For a complete reference of all APIs across other blueprints (VMS, Parking, Reports),
please refer to the project root's `API_REFERENCE.md`.
"""

from flask import Blueprint, jsonify, request
from flask_login import login_required
from app.models import db, Cluster, Tower, Flat, Resident, Facility, Booking, Attendance
from datetime import date, datetime, timedelta
from sqlalchemy import func, extract
from app.utils.helpers import sort_towers

api_bp = Blueprint('api', __name__)

# --- CASCADING SELECT API ENDPOINTS ---

@api_bp.route('/towers/<int:cluster_id>')
@login_required
def get_towers(cluster_id):
    """
    Get active towers belonging to a cluster.
    
    Path Parameters:
        cluster_id (int): The ID of the Cluster.
        
    Returns:
        JSON list of towers (id, name), logically sorted.
    """
    towers = Tower.query.filter_by(cluster_id=cluster_id, status='Active').all()
    sorted_towers = sort_towers(towers)
    return jsonify([{'id': t.id, 'name': t.name} for t in sorted_towers])

@api_bp.route('/flats/<int:tower_id>')
@login_required
def get_flats(tower_id):
    """
    Get active flats belonging to a tower.
    
    Path Parameters:
        tower_id (int): The ID of the Tower.
        
    Returns:
        JSON list of flats (id, flat_number, status) sorted by flat number.
    """
    flats = Flat.query.filter_by(tower_id=tower_id, is_active=True).order_by(Flat.flat_number).all()
    return jsonify([{'id': f.id, 'flat_number': f.flat_number, 'status': f.status} for f in flats])

@api_bp.route('/residents/<int:flat_id>')
@login_required
def get_residents(flat_id):
    """
    Get active residents belonging to a flat.
    
    Path Parameters:
        flat_id (int): The ID of the Flat.
        
    Returns:
        JSON list of residents (id, name) sorted by name.
    """
    residents = Resident.query.filter_by(flat_id=flat_id, status='Active').order_by(Resident.name).all()
    return jsonify([{'id': r.id, 'name': r.name} for r in residents])


# --- DASHBOARD CHART DATA ENDPOINTS ---

@api_bp.route('/charts/gym-trend')
@login_required
def gym_trend_chart():
    """
    Get 7-day attendance count trend for the Gym facility.
    
    Returns:
        JSON object with lists: 'labels' (days of week) and 'data' (attendance counts).
    """
    gym_facility = Facility.query.filter_by(code='GYM').first()
    if not gym_facility:
        return jsonify({'labels': [], 'data': []})
    today = date.today()
    labels = []
    data = []
    start_date = today - timedelta(days=6)
    rows = db.session.query(
        Attendance.date, func.count(Attendance.id)
    ).filter(
        Attendance.facility_id == gym_facility.id,
        Attendance.date >= start_date,
        Attendance.date <= today,
        Attendance.is_active == True
    ).group_by(Attendance.date).all()
    
    # Map both date object and string formatting to handle varying SQLAlchemy dialect outputs
    count_map = {}
    for d, val in rows:
        if d:
            if hasattr(d, 'strftime'):
                date_key = d.strftime('%Y-%m-%d')
            else:
                date_key = str(d).split()[0]
            count_map[date_key] = val

    for i in range(6, -1, -1):
        day = today - timedelta(days=i)
        day_str = day.strftime('%a (%d %b)')
        labels.append(day_str)
        data.append(count_map.get(day.strftime('%Y-%m-%d'), 0))
        
    return jsonify({
        'labels': labels,
        'data': data
    })

@api_bp.route('/charts/facility-utilization')
@login_required
def facility_utilization_chart():
    """
    Get booking vs attendance counts for all active facilities.
    Uses aggregate database queries instead of N+1 requests.
    
    Returns:
        JSON object containing facility names ('labels'), approved booking counts ('bookings'),
        and total check-in attendance counts ('attendance').
    """
    facilities = Facility.query.filter_by(status='Active').all()
    fac_ids = [f.id for f in facilities]
    fac_names = {f.id: f.name for f in facilities}
    
    # Two aggregate queries instead of 2N queries
    booking_map = dict(db.session.query(
        Booking.facility_id, func.count(Booking.id)
    ).filter(
        Booking.facility_id.in_(fac_ids),
        Booking.status == 'Approved',
        Booking.is_active == True
    ).group_by(Booking.facility_id).all()) if fac_ids else {}
    
    attendance_map = dict(db.session.query(
        Attendance.facility_id, func.count(Attendance.id)
    ).filter(Attendance.facility_id.in_(fac_ids), Attendance.is_active == True).group_by(Attendance.facility_id).all()) if fac_ids else {}
    
    labels = [fac_names[fid] for fid in fac_ids]
    booking_counts = [booking_map.get(fid, 0) for fid in fac_ids]
    attendance_counts = [attendance_map.get(fid, 0) for fid in fac_ids]
        
    return jsonify({
        'labels': labels,
        'bookings': booking_counts,
        'attendance': attendance_counts
    })

@api_bp.route('/charts/tower-density')
@login_required
def tower_density_chart():
    """
    Get tower flat occupancy statistics.
    
    Returns:
        JSON object with lists: 'labels' (tower names), 'total' (total flats),
        and 'occupied' (occupied flats count).
    """
    towers = Tower.query.filter_by(status='Active').all()
    towers = sort_towers(towers)
    tower_ids = [t.id for t in towers]
    tower_names = {t.id: t.name for t in towers}
    
    # Two aggregate queries instead of 2N queries
    total_map = dict(db.session.query(
        Flat.tower_id, func.count(Flat.id)
    ).filter(Flat.tower_id.in_(tower_ids)).group_by(Flat.tower_id).all()) if tower_ids else {}
    
    occupied_map = dict(db.session.query(
        Flat.tower_id, func.count(Flat.id)
    ).filter(Flat.tower_id.in_(tower_ids), Flat.status.in_(['Occupied', 'Owner', 'Tenant'])).group_by(Flat.tower_id).all()) if tower_ids else {}
    
    labels = [tower_names[tid] for tid in tower_ids]
    total_flats = [total_map.get(tid, 0) for tid in tower_ids]
    occupied_flats = [occupied_map.get(tid, 0) for tid in tower_ids]
        
    return jsonify({
        'labels': labels,
        'total': total_flats,
        'occupied': occupied_flats
    })

@api_bp.route('/charts/peak-hours')
@login_required
def peak_hours_chart():
    """
    Get hourly check-in distribution for Gym and Clubhouse (06:00 to 22:00).
    Uses a single aggregate database query.
    
    Returns:
        JSON object with lists: 'labels' (hour marks), 'gym' (hourly count),
        and 'club' (hourly count).
    """
    labels = [f"{h:02d}:00" for h in range(6, 23)]
    gym_data = [0] * len(labels)
    club_data = [0] * len(labels)
    
    gym = Facility.query.filter_by(code='GYM').first()
    club = Facility.query.filter_by(code='CLUB').first()
    
    # Single aggregate query instead of loading ALL records into Python
    fac_ids = [f.id for f in [gym, club] if f]
    if fac_ids:
        rows = db.session.query(
            Attendance.facility_id,
            extract('hour', Attendance.check_in).label('hr'),
            func.count().label('cnt')
        ).filter(
            Attendance.facility_id.in_(fac_ids),
            Attendance.is_active == True
        ).group_by(Attendance.facility_id, 'hr').all()
        
        for fac_id, hr, cnt in rows:
            hr = int(hr)
            if 6 <= hr <= 22:
                idx = hr - 6
                if gym and fac_id == gym.id:
                    gym_data[idx] = cnt
                elif club and fac_id == club.id:
                    club_data[idx] = cnt
                    
    return jsonify({
        'labels': labels,
        'gym': gym_data,
        'club': club_data
    })

@api_bp.route('/charts/cluster-usage')
@login_required
def cluster_usage_chart():
    """
    Get aggregate utilization (bookings + attendance) per active cluster.
    
    Returns:
        JSON object with lists: 'labels' (cluster names) and 'data' (combined total counts).
    """
    clusters = Cluster.query.filter_by(status='Active').all()
    cluster_ids = [c.id for c in clusters]
    cluster_names = {c.id: c.name for c in clusters}
    
    # Two aggregate queries instead of 2N queries
    booking_map = dict(db.session.query(
        Booking.cluster_id, func.count(Booking.id)
    ).filter(
        Booking.cluster_id.in_(cluster_ids),
        Booking.status == 'Approved',
        Booking.is_active == True
    ).group_by(Booking.cluster_id).all()) if cluster_ids else {}
    
    attendance_map = dict(db.session.query(
        Attendance.cluster_id, func.count(Attendance.id)
    ).filter(Attendance.cluster_id.in_(cluster_ids), Attendance.is_active == True).group_by(Attendance.cluster_id).all()) if cluster_ids else {}
    
    labels = [cluster_names[cid] for cid in cluster_ids]
    usage_counts = [booking_map.get(cid, 0) + attendance_map.get(cid, 0) for cid in cluster_ids]
        
    return jsonify({
        'labels': labels,
        'data': usage_counts
    })


from datetime import datetime

@api_bp.route('/facility/<int:id>/schedule')
@login_required
def facility_schedule(id):
    """
    Get schedule, rates, and booked slots for a specific facility on a given date.
    
    Path Parameters:
        id (int): Facility ID.
        
    Query Parameters:
        date (string): Date in YYYY-MM-DD format (required).
        
    Returns:
        JSON object containing 'facility' configurations (charges, hours) and 'booked_slots' list.
    """
    facility = Facility.query.get_or_404(id)
    date_str = request.args.get('date')
    if not date_str:
        return jsonify({'error': 'Date is required'}), 400
        
    try:
        query_date = datetime.strptime(date_str, '%Y-%m-%d').date()
    except ValueError:
        return jsonify({'error': 'Invalid date format, use YYYY-MM-DD'}), 400
        
    # Get all approved and pending bookings for this facility on this date
    bookings = Booking.query.filter_by(facility_id=facility.id, booking_date=query_date).filter(
        Booking.status.in_(['Approved', 'Pending'])
    ).all()
    
    booked_slots = []
    for b in bookings:
        booked_slots.append({
            'start_time': b.start_time.strftime('%H:%M'),
            'end_time': b.end_time.strftime('%H:%M'),
            'status': b.status
        })
        
    return jsonify({
        'facility': {
            'id': facility.id,
            'name': facility.name,
            'opening_hour': facility.opening_hour.strftime('%H:%M'),
            'closing_hour': facility.closing_hour.strftime('%H:%M'),
            'first_half_start': facility.first_half_start.strftime('%H:%M'),
            'first_half_end': facility.first_half_end.strftime('%H:%M'),
            'first_half_charge': float(facility.first_half_charge) if facility.first_half_charge else 0.0,
            'second_half_start': facility.second_half_start.strftime('%H:%M'),
            'second_half_end': facility.second_half_end.strftime('%H:%M'),
            'second_half_charge': float(facility.second_half_charge) if facility.second_half_charge else 0.0,
            'full_day_start': facility.full_day_start.strftime('%H:%M'),
            'full_day_end': facility.full_day_end.strftime('%H:%M'),
            'full_day_charge': float(facility.full_day_charge) if facility.full_day_charge else 0.0,
            'booking_charges': float(facility.booking_charges) if facility.booking_charges else 0.0,
            'deposit': float(facility.deposit) if facility.deposit else 0.0,
            'slot_duration_mins': facility.slot_duration_mins
        },
        'booked_slots': booked_slots
    })
