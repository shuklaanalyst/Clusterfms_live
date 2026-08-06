from flask import Blueprint, render_template, request, Response, send_file, abort, jsonify
from flask_login import login_required, current_user
from app.models import db, Cluster, Tower, Flat, Resident, Facility, Booking, Attendance
from sqlalchemy.orm import joinedload
from datetime import datetime, date, timedelta
from app.utils.helpers import sort_towers
import io
import csv

# ReportLab imports for PDF generation
from reportlab.lib.pagesizes import letter, landscape
from reportlab.lib import colors
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle

reports_bp = Blueprint('reports', __name__)

def build_filtered_query(report_type, filters):
    cluster_id = filters.get('cluster_id')
    tower_id = filters.get('tower_id')
    flat_id = filters.get('flat_id')
    facility_id = filters.get('facility_id')
    start_date = filters.get('start_date')
    end_date = filters.get('end_date')

    s_date = None
    e_date = None
    if start_date:
        s_date = datetime.strptime(start_date, '%Y-%m-%d').date()
    if end_date:
        e_date = datetime.strptime(end_date, '%Y-%m-%d').date()

    if report_type == 'residents':
        query = Resident.query.options(
            joinedload(Resident.cluster),
            joinedload(Resident.tower),
            joinedload(Resident.flat)
        )
        if cluster_id: query = query.filter_by(cluster_id=cluster_id)
        if tower_id: query = query.filter_by(tower_id=tower_id)
        if flat_id: query = query.filter_by(flat_id=flat_id)
        resident_type = filters.get('resident_type')
        if resident_type: query = query.filter_by(type=resident_type)
        return query.order_by(Resident.name)

    elif report_type == 'bookings':
        query = Booking.query.options(
            joinedload(Booking.facility),
            joinedload(Booking.resident),
            joinedload(Booking.cluster),
            joinedload(Booking.tower),
            joinedload(Booking.flat)
        ).join(Resident, Booking.resident_id == Resident.id)
        if cluster_id: query = query.filter(Booking.cluster_id == cluster_id)
        if tower_id: query = query.filter(Booking.tower_id == tower_id)
        if flat_id: query = query.filter(Booking.flat_id == flat_id)
        if facility_id: query = query.filter(Booking.facility_id == facility_id)
        if s_date: query = query.filter(Booking.booking_date >= s_date)
        if e_date: query = query.filter(Booking.booking_date <= e_date)
        resident_type = filters.get('resident_type')
        if resident_type: query = query.filter(Resident.type == resident_type)
        return query.order_by(Booking.booking_date.desc(), Booking.start_time.desc())

    elif report_type == 'attendance':
        query = Attendance.query.options(
            joinedload(Attendance.facility),
            joinedload(Attendance.resident),
            joinedload(Attendance.cluster),
            joinedload(Attendance.tower),
            joinedload(Attendance.flat)
        ).join(Resident, Attendance.resident_id == Resident.id).filter(Attendance.is_active == True)
        if cluster_id: query = query.filter(Attendance.cluster_id == cluster_id)
        if tower_id: query = query.filter(Attendance.tower_id == tower_id)
        if flat_id: query = query.filter(Attendance.flat_id == flat_id)
        if facility_id: query = query.filter(Attendance.facility_id == facility_id)
        if s_date: query = query.filter(Attendance.date >= s_date)
        if e_date: query = query.filter(Attendance.date <= e_date)
        resident_type = filters.get('resident_type')
        if resident_type: query = query.filter(Resident.type == resident_type)
        return query.order_by(Attendance.date.desc(), Attendance.check_in.desc())

    return None

@reports_bp.route('/reports', methods=['GET'])
@login_required
def list_reports():
    if current_user.role not in ['SUPER ADMIN', 'admin']:
        abort(403)
        
    report_type = request.args.get('report_type', 'residents')
    filters = {
        'cluster_id': request.args.get('cluster_id', type=int),
        'tower_id': request.args.get('tower_id', type=int),
        'flat_id': request.args.get('flat_id', type=int),
        'facility_id': request.args.get('facility_id', type=int),
        'start_date': request.args.get('start_date'),
        'end_date': request.args.get('end_date'),
        'resident_type': request.args.get('resident_type')
    }
    
    # Long Time No See report uses server-side AJAX; skip query here
    if report_type == 'long_time_no_see':
        results = []
    else:
        query = build_filtered_query(report_type, filters)
        results = query.all() if query else []
    
    clusters = Cluster.query.filter_by(status='Active').all()
    facilities = Facility.query.filter_by(status='Active').all()
    
    return render_template(
        'reports/list.html',
        report_type=report_type,
        results=results,
        filters=filters,
        clusters=clusters,
        facilities=facilities
    )

@reports_bp.route('/reports/export/<format>', methods=['GET'])
@login_required
def export_report(format):
    if current_user.role not in ['SUPER ADMIN', 'admin']:
        abort(403)
        
    report_type = request.args.get('report_type', 'residents')
    filters = {
        'cluster_id': request.args.get('cluster_id', type=int),
        'tower_id': request.args.get('tower_id', type=int),
        'flat_id': request.args.get('flat_id', type=int),
        'facility_id': request.args.get('facility_id', type=int),
        'start_date': request.args.get('start_date'),
        'end_date': request.args.get('end_date'),
        'resident_type': request.args.get('resident_type')
    }
    
    query = build_filtered_query(report_type, filters)
    results = query.all() if query else []
    data = []
    
    if report_type == 'residents':
        headers = ['Cluster', 'Tower', 'Flat', 'Resident Name', 'Type', 'Mobile', 'Email', 'Status']
        for r in results:
            data.append({
                'Cluster': r.cluster.name,
                'Tower': r.tower.name,
                'Flat': r.flat.flat_number,
                'Resident Name': r.name,
                'Type': r.type,
                'Mobile': r.mobile,
                'Email': r.email,
                'Status': r.status
            })
            
    elif report_type == 'bookings':
        headers = ['Cluster', 'Tower', 'Flat', 'Resident Name', 'Resident Type', 'Facility', 'Event', 'Date', 'Start Time', 'End Time', 'Guests', 'Status']
        for b in results:
            data.append({
                'Cluster': b.cluster.name,
                'Tower': b.tower.name,
                'Flat': b.flat.flat_number,
                'Resident Name': b.resident.name,
                'Resident Type': b.resident.type,
                'Facility': b.facility.name,
                'Event': b.event_name,
                'Date': b.booking_date.strftime('%Y-%m-%d'),
                'Start Time': b.start_time.strftime('%H:%M'),
                'End Time': b.end_time.strftime('%H:%M'),
                'Guests': b.guests_count,
                'Status': b.status
            })
            
    elif report_type == 'attendance':
        headers = ['Cluster', 'Tower', 'Flat', 'Resident Name', 'Resident Type', 'Facility', 'Date', 'Check-In', 'Check-Out', 'Duration (Mins)']
        for a in results:
            data.append({
                'Cluster': a.cluster.name,
                'Tower': a.tower.name,
                'Flat': a.flat.flat_number,
                'Resident Name': a.resident.name,
                'Resident Type': a.resident.type,
                'Facility': a.facility.name,
                'Date': a.date.strftime('%Y-%m-%d'),
                'Check-In': a.check_in.strftime('%H:%M'),
                'Check-Out': a.check_out.strftime('%H:%M') if a.check_out else 'N/A',
                'Duration (Mins)': a.duration_mins if a.duration_mins else 'N/A'
            })

    elif report_type == 'long_time_no_see':
        headers = ['Resident Name', 'Tower', 'Flat', 'Most Visited Facility', 'Total Check-Ins', 'Total Time Spent', 'Last Visit', 'Days Since Last Visit']
        from sqlalchemy import func as sa_func, desc as sa_desc
        today_date = date.today()
        base_q = db.session.query(
            Resident.id,
            Resident.name,
            Tower.name.label('tower_name'),
            Flat.flat_number,
            sa_func.count(Attendance.id).label('total_checkins'),
            sa_func.coalesce(sa_func.sum(Attendance.duration_mins), 0).label('total_duration'),
            sa_func.max(Attendance.date).label('last_visit_date')
        ).join(Attendance, Attendance.resident_id == Resident.id)\
         .join(Tower, Resident.tower_id == Tower.id)\
         .join(Flat, Resident.flat_id == Flat.id)\
         .group_by(Resident.id, Resident.name, Tower.name, Flat.flat_number)\
         .order_by(sa_func.max(Attendance.date).asc()).all()

        # Bulk fetch most visited facility
        all_ids = [u.id for u in base_q]
        most_visited_map = {}
        if all_ids:
            counts_subq = db.session.query(
                Attendance.resident_id,
                Attendance.facility_id,
                Facility.name.label('facility_name'),
                sa_func.count(Attendance.id).label('visit_count')
            ).join(Facility, Attendance.facility_id == Facility.id)\
             .filter(Attendance.resident_id.in_(all_ids))\
             .group_by(Attendance.resident_id, Attendance.facility_id, Facility.name).subquery()
            visit_counts = db.session.query(
                counts_subq.c.resident_id,
                counts_subq.c.facility_name,
                counts_subq.c.visit_count
            ).order_by(counts_subq.c.resident_id, sa_desc(counts_subq.c.visit_count)).all()
            for res_id, fac_name, _ in visit_counts:
                if res_id not in most_visited_map:
                    most_visited_map[res_id] = fac_name

        for user in base_q:
            dur_h = int(user.total_duration // 60)
            dur_m = int(user.total_duration % 60)
            days_since = (today_date - user.last_visit_date).days if user.last_visit_date else 'N/A'
            last_visit_str = user.last_visit_date.strftime('%d %b %Y') if user.last_visit_date else 'N/A'
            data.append({
                'Resident Name': user.name,
                'Tower': user.tower_name,
                'Flat': user.flat_number,
                'Most Visited Facility': most_visited_map.get(user.id, 'N/A'),
                'Total Check-Ins': user.total_checkins,
                'Total Time Spent': f"{dur_h}h {dur_m}m",
                'Last Visit': last_visit_str,
                'Days Since Last Visit': days_since
            })
            
    if format == 'csv':
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(headers)
        for row in data:
            writer.writerow([row[h] for h in headers])
        response = Response(output.getvalue(), mimetype='text/csv')
        response.headers['Content-Disposition'] = f"attachment; filename={report_type}_report_{date.today().strftime('%Y%m%d')}.csv"
        return response
        
    elif format == 'excel':
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.title = "Report"
        # Write headers
        ws.append(headers)
        # Write data rows
        for row in data:
            ws.append([row[h] for h in headers])
        
        output = io.BytesIO()
        wb.save(output)
        output.seek(0)
        return send_file(
            output,
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            as_attachment=True,
            download_name=f"{report_type}_report_{date.today().strftime('%Y%m%d')}.xlsx"
        )
        
    elif format == 'pdf':
        output = io.BytesIO()
        doc = SimpleDocTemplate(output, pagesize=landscape(letter), rightMargin=30, leftMargin=30, topMargin=30, bottomMargin=30)
        elements = []
        styles = getSampleStyleSheet()
        
        title_style = ParagraphStyle(
            'ReportTitle',
            parent=styles['Heading1'],
            fontSize=18,
            textColor=colors.HexColor('#0d6efd'),
            spaceAfter=15
        )
        elements.append(Paragraph(f"Cluster - {report_type.capitalize()} Report", title_style))
        elements.append(Paragraph(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}", styles['Normal']))
        elements.append(Spacer(1, 15))
        
        table_data = [headers]
        for row in data:
            table_row = [str(row[h]) for h in headers]
            table_data.append(table_row)
            
        col_width = (doc.width) / len(headers)
        col_widths = [col_width] * len(headers)
        t = Table(table_data, colWidths=col_widths, repeatRows=1)
        
        t.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#1f2937')),
            ('TEXTCOLOR', (0,0), (-1,0), colors.whitesmoke),
            ('ALIGN', (0,0), (-1,-1), 'LEFT'),
            ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'),
            ('FONTSIZE', (0,0), (-1,0), 9),
            ('BOTTOMPADDING', (0,0), (-1,0), 8),
            ('TOPPADDING', (0,0), (-1,0), 8),
            ('BACKGROUND', (0,1), (-1,-1), colors.HexColor('#f9fafb')),
            ('ROWBACKGROUNDS', (0,1), (-1,-1), [colors.HexColor('#ffffff'), colors.HexColor('#f3f4f6')]),
            ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor('#e5e7eb')),
            ('FONTNAME', (0,1), (-1,-1), 'Helvetica'),
            ('FONTSIZE', (0,1), (-1,-1), 8),
            ('BOTTOMPADDING', (0,1), (-1,-1), 5),
            ('TOPPADDING', (0,1), (-1,-1), 5),
        ]))
        
        elements.append(t)
        doc.build(elements)
        
        output.seek(0)
        return send_file(
            output,
            mimetype='application/pdf',
            as_attachment=True,
            download_name=f"{report_type}_report_{date.today().strftime('%Y%m%d')}.pdf"
        )
        
    else:
        abort(400)

from sqlalchemy import func, desc


@reports_bp.route('/reports/api/long-time-no-see', methods=['GET'])
@login_required
def long_time_no_see_api():
    """Server-side DataTables API for the Long Time No See report."""
    if current_user.role not in ['SUPER ADMIN', 'admin']:
        return jsonify({'error': 'Unauthorized'}), 403

    draw = request.args.get('draw', 1, type=int)
    start = request.args.get('start', 0, type=int)
    length = request.args.get('length', 10, type=int)
    search_value = request.args.get('search[value]', '').strip()
    order_col_idx = request.args.get('order[0][column]', 7, type=int)
    order_dir = request.args.get('order[0][dir]', 'desc')

    today_date = date.today()

    # Base aggregation query
    base_q = db.session.query(
        Resident.id,
        Resident.name,
        Tower.name.label('tower_name'),
        Flat.flat_number,
        func.count(Attendance.id).label('total_checkins'),
        func.coalesce(func.sum(Attendance.duration_mins), 0).label('total_duration'),
        func.max(Attendance.date).label('last_visit_date')
    ).join(Attendance, Attendance.resident_id == Resident.id)\
     .join(Tower, Resident.tower_id == Tower.id)\
     .join(Flat, Resident.flat_id == Flat.id)\
     .group_by(Resident.id, Resident.name, Tower.name, Flat.flat_number)

    # Wrap in subquery for search filtering
    subq = base_q.subquery()
    outer_q = db.session.query(subq)

    # Total records (before search)
    records_total = outer_q.count()

    # Apply search filter
    if search_value:
        outer_q = outer_q.filter(
            subq.c.name.ilike(f'%{search_value}%') |
            subq.c.tower_name.ilike(f'%{search_value}%') |
            subq.c.flat_number.ilike(f'%{search_value}%')
        )
    records_filtered = outer_q.count()

    # Column ordering map
    order_columns = {
        0: subq.c.name,
        1: subq.c.tower_name,
        2: subq.c.flat_number,
        4: subq.c.total_checkins,
        5: subq.c.total_duration,
        6: subq.c.last_visit_date,
        7: subq.c.last_visit_date  # Days Since Last Visit = oldest last_visit first
    }
    order_column = order_columns.get(order_col_idx, subq.c.last_visit_date)
    if order_col_idx == 7:
        # Days Since Last Visit: desc means most days = oldest visit = asc date
        outer_q = outer_q.order_by(order_column.asc() if order_dir == 'desc' else order_column.desc())
    else:
        outer_q = outer_q.order_by(order_column.desc() if order_dir == 'desc' else order_column.asc())

    # Pagination
    rows = outer_q.offset(start).limit(length).all()

    # Bulk fetch most visited facility for this page of results
    page_ids = [r.id for r in rows]
    most_visited_map = {}
    if page_ids:
        counts_subq = db.session.query(
            Attendance.resident_id,
            Attendance.facility_id,
            Facility.name.label('facility_name'),
            func.count(Attendance.id).label('visit_count')
        ).join(Facility, Attendance.facility_id == Facility.id)\
         .filter(Attendance.resident_id.in_(page_ids))\
         .group_by(Attendance.resident_id, Attendance.facility_id, Facility.name).subquery()

        visit_counts = db.session.query(
            counts_subq.c.resident_id,
            counts_subq.c.facility_name,
            counts_subq.c.visit_count
        ).order_by(counts_subq.c.resident_id, desc(counts_subq.c.visit_count)).all()

        for res_id, fac_name, _ in visit_counts:
            if res_id not in most_visited_map:
                most_visited_map[res_id] = fac_name

    # Build response data
    data = []
    for row in rows:
        dur_h = int(row.total_duration // 60)
        dur_m = int(row.total_duration % 60)
        days_since = (today_date - row.last_visit_date).days if row.last_visit_date else 0
        last_visit_str = row.last_visit_date.strftime('%d %b %Y') if row.last_visit_date else 'N/A'
        data.append({
            'name': row.name,
            'tower': row.tower_name,
            'flat': row.flat_number,
            'most_visited_facility': most_visited_map.get(row.id, 'N/A'),
            'total_checkins': row.total_checkins,
            'total_time_spent': f"{dur_h}h {dur_m}m",
            'last_visit': last_visit_str,
            'days_since_last_visit': days_since
        })

    return jsonify({
        'draw': draw,
        'recordsTotal': records_total,
        'recordsFiltered': records_filtered,
        'data': data
    })


@reports_bp.route('/analytics', methods=['GET'])
@login_required
def analytics():
    if current_user.role not in ['SUPER ADMIN', 'admin']:
        abort(403)
        
    towers = Tower.query.filter_by(status='Active').all()
    towers = sort_towers(towers)
    facilities = Facility.query.filter_by(status='Active').order_by(Facility.name).all()
    
    return render_template(
        'reports/analytics.html',
        towers=towers,
        facilities=facilities,
        title="Analytics Dashboard"
    )

@reports_bp.route('/api/analytics-data', methods=['GET'])
@login_required
def api_analytics_data():
    if current_user.role not in ['SUPER ADMIN', 'admin']:
        return jsonify({'error': 'Unauthorized'}), 403
        
    from datetime import datetime, date, timedelta, timezone
    from sqlalchemy import func, extract, case, and_, or_, cast, Integer
    
    start_date_str = request.args.get('start_date')
    end_date_str = request.args.get('end_date')
    tower_id = request.args.get('tower_id', type=int)
    facility_id = request.args.get('facility_id', type=int)
    resident_type = request.args.get('resident_type')
    slot_type = request.args.get('slot_type')
    status = request.args.get('status')
    
    pane = request.args.get('pane', 'pane-recent-bookings')
    
    start_date = None
    end_date = None
    if start_date_str:
        try:
            start_date = datetime.strptime(start_date_str, '%Y-%m-%d').date()
        except ValueError:
            pass
    if end_date_str:
        try:
            end_date = datetime.strptime(end_date_str, '%Y-%m-%d').date()
        except ValueError:
            pass
            
    # Helper to construct query
    def get_base_booking_query(extra_filters=True):
        query = db.session.query(Booking).join(Resident, Booking.resident_id == Resident.id).join(Facility, Booking.facility_id == Facility.id)
        if start_date:
            query = query.filter(Booking.booking_date >= start_date)
        if end_date:
            query = query.filter(Booking.booking_date <= end_date)
        if tower_id:
            query = query.filter(Booking.tower_id == tower_id)
        if facility_id:
            query = query.filter(Booking.facility_id == facility_id)
        if resident_type:
            query = query.filter(Resident.type == resident_type)
        if slot_type:
            query = query.filter(Booking.slot_type == slot_type)
        if status and extra_filters:
            query = query.filter(Booking.status == status)
        return query

    # Base query for counts (no status filter)
    base_q_no_status = get_base_booking_query(extra_filters=False).filter(Booking.is_active == True)
    
    # KPIs: Always calculate (lightweight aggregations)
    approved_bookings = base_q_no_status.filter(Booking.status == 'Approved').count()
    total_bookings = base_q_no_status.count()
    total_bookings_all = total_bookings
    
    pending_bookings = base_q_no_status.filter(Booking.status == 'Pending').count()
    cancelled_bookings = base_q_no_status.filter(Booking.status == 'Cancelled').count()
    rejected_bookings = base_q_no_status.filter(Booking.status == 'Rejected').count()
    
    today_bookings = base_q_no_status.filter(Booking.booking_date == date.today(), Booking.status == 'Approved').count()
    upcoming_bookings = base_q_no_status.filter(Booking.booking_date >= date.today(), Booking.status == 'Approved').count()
    completed_bookings = base_q_no_status.filter(Booking.booking_date < date.today(), Booking.status == 'Approved').count()
    
    approved_q = base_q_no_status.filter(Booking.status == 'Approved')
    total_revenue_dec = approved_q.with_entities(func.sum(Booking.applied_charge)).scalar() or 0.0
    total_revenue = float(total_revenue_dec)
    
    deposits_collected_dec = approved_q.with_entities(func.sum(Facility.deposit)).scalar() or 0.0
    deposits_collected = float(deposits_collected_dec)
    
    pending_q = base_q_no_status.filter(Booking.status == 'Pending')
    pending_deposits_dec = pending_q.with_entities(func.sum(Facility.deposit)).scalar() or 0.0
    pending_deposits = float(pending_deposits_dec)
    
    avg_booking_value = total_revenue / max(1, approved_bookings)
    
    total_facilities = Facility.query.filter(Facility.is_active.is_not(False)).count()
    active_facilities = Facility.query.filter((Facility.status == 'Active') & (Facility.is_active.is_not(False))).count()
    
    active_members = Resident.query.filter_by(status='Active').count()
    new_members = Resident.query.filter(
        Resident.status == 'Active', 
        Resident.created_at >= datetime.now(timezone.utc) - timedelta(days=30)
    ).count()

    # Most / Least Booked Facility
    booked_sub = db.session.query(
        Booking.facility_id,
        func.count(Booking.id).label('cnt')
    ).join(Resident, Booking.resident_id == Resident.id)\
     .filter(Booking.is_active == True, Booking.status == 'Approved')
     
    if start_date: booked_sub = booked_sub.filter(Booking.booking_date >= start_date)
    if end_date: booked_sub = booked_sub.filter(Booking.booking_date <= end_date)
    if tower_id: booked_sub = booked_sub.filter(Booking.tower_id == tower_id)
    if facility_id: booked_sub = booked_sub.filter(Booking.facility_id == facility_id)
    if resident_type: booked_sub = booked_sub.filter(Resident.type == resident_type)
    if slot_type: booked_sub = booked_sub.filter(Booking.slot_type == slot_type)
    
    booked_sub = booked_sub.group_by(Booking.facility_id).subquery()
    
    booked_stats = db.session.query(
        Facility.name,
        func.coalesce(booked_sub.c.cnt, 0).label('cnt')
    ).outerjoin(booked_sub, Facility.id == booked_sub.c.facility_id)\
     .filter(Facility.status == 'Active')\
     .order_by(func.coalesce(booked_sub.c.cnt, 0).desc(), Facility.name).all()
     
    has_approved_bookings = booked_stats and int(booked_stats[0][1]) > 0
    most_booked_facility = booked_stats[0][0] if has_approved_bookings else 'N/A'
    least_booked_facility = booked_stats[-1][0] if has_approved_bookings else 'N/A'

    # Initialize response structures
    trends = {'labels': [], 'bookings': [], 'revenue': []}
    peak_hours = {'labels': [], 'counts': []}
    weekday_weekend = {'weekend': 0, 'weekday': 0}
    status_distribution = {}
    facility_performance_data = []
    recent_bookings_list = []
    top_users_list = []
    rev_summary_list = []
    insights = {
        'highest_revenue_facility': 'N/A',
        'lowest_utilization_facility': 'N/A',
        'highest_booking_day': 'N/A',
        'bookings_growth': 0.0,
        'revenue_growth': 0.0
    }
    month_names = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

    # PANE-SPECIFIC LAZY LOADING
    if pane == 'pane-recent-bookings':
        # Load Recent Bookings
        base_q = get_base_booking_query(extra_filters=True).filter(Booking.is_active == True)
        recent_bookings = base_q.order_by(Booking.booking_date.desc(), Booking.start_time.desc()).limit(50).all()
        for b in recent_bookings:
            recent_bookings_list.append({
                'id': b.id,
                'resident_name': b.resident.name,
                'facility_name': b.facility.name,
                'event_name': b.event_name,
                'booking_date': b.booking_date.strftime('%Y-%m-%d'),
                'time_range': f"{b.start_time.strftime('%H:%M')} - {b.end_time.strftime('%H:%M')}",
                'charges': float(b.applied_charge or 0.0),
                'status': b.status
            })

        # Load Status Distribution
        status_data = db.session.query(
            Booking.status,
            func.count(Booking.id)
        ).join(Resident, Booking.resident_id == Resident.id).filter(
            Booking.is_active == True
        )
        if start_date: status_data = status_data.filter(Booking.booking_date >= start_date)
        if end_date: status_data = status_data.filter(Booking.booking_date <= end_date)
        if tower_id: status_data = status_data.filter(Booking.tower_id == tower_id)
        if facility_id: status_data = status_data.filter(Booking.facility_id == facility_id)
        if resident_type: status_data = status_data.filter(Resident.type == resident_type)
        if slot_type: status_data = status_data.filter(Booking.slot_type == slot_type)
        status_data = status_data.group_by(Booking.status).all()
        status_distribution = dict(status_data)

    elif pane == 'pane-facility-perf':
        # Load Facility Performance
        booking_sub = db.session.query(
            Booking.facility_id,
            func.count(Booking.id).label('total_bookings'),
            func.sum(case((Booking.status == 'Approved', Booking.applied_charge), else_=0)).label('revenue'),
            func.sum(case((Booking.status == 'Approved', Facility.deposit), else_=0)).label('deposits'),
            func.sum(case((Booking.status == 'Cancelled', 1), else_=0)).label('cancelled'),
            func.sum(case((Booking.status == 'Approved', 1), else_=0)).label('approved')
        ).join(Facility, Booking.facility_id == Facility.id).join(Resident, Booking.resident_id == Resident.id).filter(Booking.is_active == True)
        
        if start_date: booking_sub = booking_sub.filter(Booking.booking_date >= start_date)
        if end_date: booking_sub = booking_sub.filter(Booking.booking_date <= end_date)
        if tower_id: booking_sub = booking_sub.filter(Booking.tower_id == tower_id)
        if facility_id: booking_sub = booking_sub.filter(Booking.facility_id == facility_id)
        if resident_type: booking_sub = booking_sub.filter(Resident.type == resident_type)
        if slot_type: booking_sub = booking_sub.filter(Booking.slot_type == slot_type)
        if status: booking_sub = booking_sub.filter(Booking.status == status)
        booking_sub = booking_sub.group_by(Booking.facility_id).subquery()
        
        fac_performance = db.session.query(
            Facility.name,
            func.coalesce(booking_sub.c.total_bookings, 0),
            func.coalesce(booking_sub.c.revenue, 0.0),
            func.coalesce(booking_sub.c.deposits, 0.0),
            func.coalesce(booking_sub.c.cancelled, 0),
            func.coalesce(booking_sub.c.approved, 0)
        ).outerjoin(booking_sub, Facility.id == booking_sub.c.facility_id).order_by(Facility.name).all()
        
        for row in fac_performance:
            f_name, total_b, rev, dep, canc, approved = row
            total_b = int(total_b)
            canc = int(canc)
            approved = int(approved)
            rev = float(rev)
            dep = float(dep)
            util_rate = (approved / max(1, total_b)) * 100
            
            facility_performance_data.append({
                'name': f_name,
                'total_bookings': total_b,
                'revenue': rev,
                'deposits': dep,
                'cancelled': canc,
                'utilization_rate': round(util_rate, 2),
                'avg_value': round(rev / max(1, approved), 2)
            })

        # Load Weekday vs Weekend (Approved only)
        dialect_name = db.engine.name
        if dialect_name == 'sqlite':
            weekend_cond = func.strftime('%w', Booking.booking_date).in_(['0', '6'])
        elif dialect_name == 'postgresql':
            weekend_cond = extract('dow', Booking.booking_date).in_([0, 6])
        else:
            weekend_cond = func.dayofweek(Booking.booking_date).in_([1, 7])

        day_types = db.session.query(
            case(
                (weekend_cond, 'Weekend'),
                else_='Weekday'
            ).label('day_type'),
            func.count(Booking.id)
        ).join(Resident, Booking.resident_id == Resident.id).filter(
            Booking.is_active == True,
            Booking.status == 'Approved'
        )
        if start_date: day_types = day_types.filter(Booking.booking_date >= start_date)
        if end_date: day_types = day_types.filter(Booking.booking_date <= end_date)
        if tower_id: day_types = day_types.filter(Booking.tower_id == tower_id)
        if facility_id: day_types = day_types.filter(Booking.facility_id == facility_id)
        if resident_type: day_types = day_types.filter(Resident.type == resident_type)
        if slot_type: day_types = day_types.filter(Booking.slot_type == slot_type)
        day_types = day_types.group_by('day_type').all()
        day_types_dict = dict(day_types)
        weekday_weekend = {
            'weekend': day_types_dict.get('Weekend', 0),
            'weekday': day_types_dict.get('Weekday', 0)
        }

        # Load Peak Hours (Approved only)
        hour_data = db.session.query(
            extract('hour', Booking.start_time).label('hr'),
            func.count(Booking.id)
        ).join(Resident, Booking.resident_id == Resident.id).filter(
            Booking.is_active == True,
            Booking.status == 'Approved'
        )
        if start_date: hour_data = hour_data.filter(Booking.booking_date >= start_date)
        if end_date: hour_data = hour_data.filter(Booking.booking_date <= end_date)
        if tower_id: hour_data = hour_data.filter(Booking.tower_id == tower_id)
        if facility_id: hour_data = hour_data.filter(Booking.facility_id == facility_id)
        if resident_type: hour_data = hour_data.filter(Resident.type == resident_type)
        if slot_type: hour_data = hour_data.filter(Booking.slot_type == slot_type)
        hour_data = hour_data.group_by('hr').order_by('hr').all()
        peak_hours = {
            'labels': [f"{int(h):02d}:00" for h, c in hour_data],
            'counts': [c for h, c in hour_data]
        }

    elif pane == 'pane-revenue-summary':
        # Load Revenue Summary Table
        rev_summary_query = db.session.query(
            extract('year', Booking.booking_date).label('yr'),
            extract('month', Booking.booking_date).label('mon'),
            func.sum(case((Booking.status == 'Approved', 1), else_=0)).label('booking_count'),
            func.sum(case((Booking.status == 'Approved', Booking.applied_charge), else_=0)).label('revenue'),
            func.sum(case((Booking.status == 'Approved', Facility.deposit), else_=0)).label('deposits')
        ).join(Facility, Booking.facility_id == Facility.id).join(Resident, Booking.resident_id == Resident.id).filter(Booking.is_active == True)
        if start_date: rev_summary_query = rev_summary_query.filter(Booking.booking_date >= start_date)
        if end_date: rev_summary_query = rev_summary_query.filter(Booking.booking_date <= end_date)
        if tower_id: rev_summary_query = rev_summary_query.filter(Booking.tower_id == tower_id)
        if facility_id: rev_summary_query = rev_summary_query.filter(Booking.facility_id == facility_id)
        if resident_type: rev_summary_query = rev_summary_query.filter(Resident.type == resident_type)
        if slot_type: rev_summary_query = rev_summary_query.filter(Booking.slot_type == slot_type)
        if status: rev_summary_query = rev_summary_query.filter(Booking.status == status)
        rev_summary_query = rev_summary_query.group_by('yr', 'mon').order_by('yr', 'mon').all()
        
        for row in rev_summary_query:
            yr, mon, count, rev, dep = row
            rev_summary_list.append({
                'month': f"{month_names[int(mon)-1]} {int(yr)}",
                'bookings_count': int(count or 0),
                'revenue': float(rev or 0.0),
                'deposits': float(dep or 0.0)
            })

        # Load Monthly Booking & Revenue Trends
        trend_data = db.session.query(
            extract('year', Booking.booking_date).label('yr'),
            extract('month', Booking.booking_date).label('mon'),
            func.count(Booking.id).label('cnt'),
            func.sum(Booking.applied_charge).label('rev')
        ).join(Resident, Booking.resident_id == Resident.id).filter(
            Booking.is_active == True,
            Booking.status == 'Approved'
        )
        if start_date: trend_data = trend_data.filter(Booking.booking_date >= start_date)
        if end_date: trend_data = trend_data.filter(Booking.booking_date <= end_date)
        if tower_id: trend_data = trend_data.filter(Booking.tower_id == tower_id)
        if facility_id: trend_data = trend_data.filter(Booking.facility_id == facility_id)
        if resident_type: trend_data = trend_data.filter(Resident.type == resident_type)
        if slot_type: trend_data = trend_data.filter(Booking.slot_type == slot_type)
        trend_data = trend_data.group_by('yr', 'mon').order_by('yr', 'mon').all()
        trends = {
            'labels': [f"{month_names[int(mon)-1]} {int(yr)}" for yr, mon, cnt, rev in trend_data],
            'bookings': [cnt for yr, mon, cnt, rev in trend_data],
            'revenue': [float(rev or 0.0) for yr, mon, cnt, rev in trend_data]
        }

        # Facility Performance (re-used for horizontal bar chart dataset)
        booking_sub = db.session.query(
            Booking.facility_id,
            func.sum(case((Booking.status == 'Approved', Booking.applied_charge), else_=0)).label('revenue'),
            func.sum(case((Booking.status == 'Approved', Facility.deposit), else_=0)).label('deposits')
        ).join(Facility, Booking.facility_id == Facility.id).join(Resident, Booking.resident_id == Resident.id).filter(Booking.is_active == True)
        if start_date: booking_sub = booking_sub.filter(Booking.booking_date >= start_date)
        if end_date: booking_sub = booking_sub.filter(Booking.booking_date <= end_date)
        if tower_id: booking_sub = booking_sub.filter(Booking.tower_id == tower_id)
        if facility_id: booking_sub = booking_sub.filter(Booking.facility_id == facility_id)
        if resident_type: booking_sub = booking_sub.filter(Resident.type == resident_type)
        if slot_type: booking_sub = booking_sub.filter(Booking.slot_type == slot_type)
        booking_sub = booking_sub.group_by(Booking.facility_id).subquery()

        fac_performance = db.session.query(
            Facility.name,
            func.coalesce(booking_sub.c.revenue, 0.0),
            func.coalesce(booking_sub.c.deposits, 0.0)
        ).outerjoin(booking_sub, Facility.id == booking_sub.c.facility_id).order_by(Facility.name).all()

        for row in fac_performance:
            f_name, rev, dep = row
            facility_performance_data.append({
                'name': f_name,
                'total_bookings': 0,
                'revenue': float(rev),
                'deposits': float(dep),
                'cancelled': 0,
                'utilization_rate': 0.0,
                'avg_value': 0.0
            })

    elif pane == 'pane-top-users':
        # Load Top Users Leaderboard
        top_users_query = db.session.query(
            Resident.name,
            Flat.flat_number,
            func.count(Booking.id).label('booking_count'),
            func.sum(case((Booking.status == 'Approved', Booking.applied_charge), else_=0)).label('total_spend'),
            func.max(Booking.booking_date).label('last_booking')
        ).join(Booking, Booking.resident_id == Resident.id)\
         .join(Flat, Resident.flat_id == Flat.id)\
         .filter(Booking.is_active == True)
        if start_date: top_users_query = top_users_query.filter(Booking.booking_date >= start_date)
        if end_date: top_users_query = top_users_query.filter(Booking.booking_date <= end_date)
        if tower_id: top_users_query = top_users_query.filter(Booking.tower_id == tower_id)
        if facility_id: top_users_query = top_users_query.filter(Booking.facility_id == facility_id)
        if resident_type: top_users_query = top_users_query.filter(Resident.type == resident_type)
        if slot_type: top_users_query = top_users_query.filter(Booking.slot_type == slot_type)
        if status: top_users_query = top_users_query.filter(Booking.status == status)
        top_users_query = top_users_query.group_by(Resident.name, Flat.flat_number).order_by(func.count(Booking.id).desc()).limit(10).all()
        
        for row in top_users_query:
            name, flat_no, count, spend, last_date = row
            top_users_list.append({
                'name': name,
                'flat': flat_no,
                'booking_count': count,
                'total_spend': float(spend or 0.0),
                'last_booking': last_date.strftime('%Y-%m-%d') if last_date else 'N/A'
            })

    elif pane == 'pane-insights':
        # Load Insights Data
        rev_stats = db.session.query(
            Facility.name,
            func.sum(Booking.applied_charge).label('rev')
        ).join(Booking, Booking.facility_id == Facility.id).filter(
            Booking.is_active == True,
            Booking.status == 'Approved'
        )
        if start_date: rev_stats = rev_stats.filter(Booking.booking_date >= start_date)
        if end_date: rev_stats = rev_stats.filter(Booking.booking_date <= end_date)
        if tower_id: rev_stats = rev_stats.filter(Booking.tower_id == tower_id)
        if facility_id: rev_stats = rev_stats.filter(Booking.facility_id == facility_id)
        if resident_type: rev_stats = rev_stats.filter(Resident.type == resident_type)
        if slot_type: rev_stats = rev_stats.filter(Booking.slot_type == slot_type)
        rev_stats = rev_stats.group_by(Facility.name).order_by(func.sum(Booking.applied_charge).desc()).first()
        highest_revenue_facility = rev_stats[0] if (rev_stats and rev_stats[1] and float(rev_stats[1]) > 0.0) else 'N/A'

        lowest_utilization_facility = least_booked_facility

        dialect_name = db.engine.name
        if dialect_name == 'sqlite':
            day_expr = cast(func.strftime('%w', Booking.booking_date), Integer).label('dw')
            day_names = {0: 'Sunday', 1: 'Monday', 2: 'Tuesday', 3: 'Wednesday', 4: 'Thursday', 5: 'Friday', 6: 'Saturday'}
        elif dialect_name == 'postgresql':
            day_expr = cast(extract('dow', Booking.booking_date), Integer).label('dw')
            day_names = {0: 'Sunday', 1: 'Monday', 2: 'Tuesday', 3: 'Wednesday', 4: 'Thursday', 5: 'Friday', 6: 'Saturday'}
        else:
            day_expr = func.dayofweek(Booking.booking_date).label('dw')
            day_names = {1: 'Sunday', 2: 'Monday', 3: 'Tuesday', 4: 'Wednesday', 5: 'Thursday', 6: 'Friday', 7: 'Saturday'}

        day_freq = db.session.query(
            day_expr,
            func.count(Booking.id)
        ).join(Resident, Booking.resident_id == Resident.id).filter(
            Booking.is_active == True,
            Booking.status == 'Approved'
        )
        if start_date: day_freq = day_freq.filter(Booking.booking_date >= start_date)
        if end_date: day_freq = day_freq.filter(Booking.booking_date <= end_date)
        if tower_id: day_freq = day_freq.filter(Booking.tower_id == tower_id)
        if facility_id: day_freq = day_freq.filter(Booking.facility_id == facility_id)
        if resident_type: day_freq = day_freq.filter(Resident.type == resident_type)
        if slot_type: day_freq = day_freq.filter(Booking.slot_type == slot_type)
        day_freq = day_freq.group_by('dw').order_by(func.count(Booking.id).desc()).first()
        highest_booking_day = day_names[int(day_freq[0])] if day_freq and day_freq[0] is not None else 'N/A'

        # Growth rates
        bookings_growth = 0.0
        revenue_growth = 0.0
        if start_date and end_date:
            duration = (end_date - start_date).days + 1
            prev_start = start_date - timedelta(days=duration)
            prev_end = end_date - timedelta(days=duration)
            
            prev_bookings_q = db.session.query(Booking).join(Resident, Booking.resident_id == Resident.id).filter(
                Booking.is_active == True,
                Booking.booking_date >= prev_start,
                Booking.booking_date <= prev_end
            )
            if tower_id: prev_bookings_q = prev_bookings_q.filter(Booking.tower_id == tower_id)
            if facility_id: prev_bookings_q = prev_bookings_q.filter(Booking.facility_id == facility_id)
            if resident_type: prev_bookings_q = prev_bookings_q.filter(Resident.type == resident_type)
            if slot_type: prev_bookings_q = prev_bookings_q.filter(Booking.slot_type == slot_type)
            prev_bookings = prev_bookings_q.count()
            
            prev_revenue_q = db.session.query(func.sum(Booking.applied_charge)).join(Resident, Booking.resident_id == Resident.id).filter(
                Booking.is_active == True,
                Booking.status == 'Approved',
                Booking.booking_date >= prev_start,
                Booking.booking_date <= prev_end
            )
            if tower_id: prev_revenue_q = prev_revenue_q.filter(Booking.tower_id == tower_id)
            if facility_id: prev_revenue_q = prev_revenue_q.filter(Booking.facility_id == facility_id)
            if resident_type: prev_revenue_q = prev_revenue_q.filter(Resident.type == resident_type)
            if slot_type: prev_revenue_q = prev_revenue_q.filter(Booking.slot_type == slot_type)
            prev_revenue = float(prev_revenue_q.scalar() or 0.0)
            
            current_bookings = total_bookings
            current_revenue = total_revenue
            
            bookings_growth = ((current_bookings - prev_bookings) / max(1, prev_bookings)) * 100
            revenue_growth = ((current_revenue - prev_revenue) / max(1, prev_revenue)) * 100

        insights = {
            'highest_revenue_facility': highest_revenue_facility,
            'lowest_utilization_facility': lowest_utilization_facility,
            'highest_booking_day': highest_booking_day,
            'bookings_growth': round(bookings_growth, 2),
            'revenue_growth': round(revenue_growth, 2)
        }

    # Build response payload
    payload = {
        'kpi': {
            'total_bookings': total_bookings,
            'approved_bookings': approved_bookings,
            'pending_bookings': pending_bookings,
            'cancelled_bookings': cancelled_bookings,
            'today_bookings': today_bookings,
            'upcoming_bookings': upcoming_bookings,
            'completed_bookings': approved_bookings, # 'Completed Booking' KPI represents Admin Approved Bookings
            'total_revenue': total_revenue,
            'deposits_collected': deposits_collected,
            'pending_deposits': pending_deposits,
            'avg_booking_value': round(avg_booking_value, 2),
            'total_facilities': total_facilities,
            'active_facilities': active_facilities,
            'active_members': active_members,
            'new_members': new_members,
            'most_booked_facility': most_booked_facility,
            'least_booked_facility': least_booked_facility,
            'utilization_rate': round((approved_bookings / max(1, total_bookings_all)) * 100, 2)
        },
        'trends': trends,
        'peak_hours': peak_hours,
        'weekday_weekend': weekday_weekend,
        'status_distribution': {
            'Approved': max(0, status_distribution.get('Approved', 0) - completed_bookings) if status_distribution else 0, # Active Approved
            'Pending': status_distribution.get('Pending', 0) if status_distribution else 0,
            'Cancelled': status_distribution.get('Cancelled', 0) if status_distribution else 0,
            'Rejected': (status_distribution.get('Rejected', 0) + rejected_bookings) if status_distribution else 0,
            'Completed': completed_bookings
        },
        'facility_performance': facility_performance_data,
        'recent_bookings': recent_bookings_list,
        'top_users': top_users_list,
        'revenue_summary': rev_summary_list,
        'insights': insights
    }
    
    return jsonify(payload)
