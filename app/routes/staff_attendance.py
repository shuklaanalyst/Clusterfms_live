import os
import csv
import io
import pytz
from datetime import datetime, date, time, timedelta, UTC
from flask import Blueprint, render_template, redirect, url_for, flash, request, jsonify, abort, current_app, send_file
from flask_login import login_required, current_user
from app.models import db, User, UserAttendance, Tenant
from app.routes.visitor import roles_required, get_system_timezone
from app import csrf
from app.routes.auth import log_activity
from openpyxl import Workbook
from reportlab.lib.pagesizes import letter, landscape
from reportlab.lib import colors
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle

staff_attendance_bp = Blueprint('staff_attendance', __name__)

def get_ist_now():
    ist = pytz.timezone('Asia/Kolkata')
    return datetime.now(pytz.utc).astimezone(ist)

def format_duration(duration_mins):
    if duration_mins is None:
        return 'In Progress'
    hours = duration_mins // 60
    mins = duration_mins % 60
    parts = []
    if hours > 0:
        parts.append(f"{hours} Hour{'s' if hours != 1 else ''}")
    if mins > 0 or not parts:
        parts.append(f"{mins} Minute{'s' if mins != 1 else ''}")
    return " ".join(parts)

@staff_attendance_bp.route('/check-in-out')
@login_required
@roles_required('SUPER ADMIN', 'admin', 'Security Guard', 'Staff')
def check_in_out():
    from app.utils.permissions import has_menu_permission
    if not has_menu_permission('staff_check_in_out'):
        abort(403)
        
    now_ist = get_ist_now()
    today_ist = now_ist.date()
    
    # Get active check-in (where check_out_time is None)
    active_log = UserAttendance.query.filter_by(
        user_id=current_user.id,
        check_out_time=None
    ).order_by(UserAttendance.check_in_time.desc()).first()
    
    return render_template(
        'attendance/check_in_out.html',
        active_log=active_log,
        today=today_ist
    )

@staff_attendance_bp.route('/api/status', methods=['GET'])
@login_required
@roles_required('SUPER ADMIN', 'admin', 'Security Guard', 'Staff')
def api_status():
    try:
        active_log = UserAttendance.query.filter_by(
            user_id=current_user.id,
            check_out_time=None
        ).order_by(UserAttendance.check_in_time.desc()).first()
        
        return jsonify({
            'success': True,
            'is_checked_in': active_log is not None,
            'check_in_time': active_log.check_in_time.isoformat() if active_log and active_log.check_in_time else None,
            'status': active_log.status if active_log else None
        })
    except Exception as e:
        return jsonify({'success': False, 'message': f"Server error: {str(e)}"}), 500

@staff_attendance_bp.route('/check-in', methods=['POST'])
@csrf.exempt
@login_required
@roles_required('SUPER ADMIN', 'admin', 'Security Guard', 'Staff')
def check_in():
    try:
        if current_user.role.lower() == 'resident':
            if request.is_json:
                return jsonify({'success': False, 'message': 'Residents are not permitted to use the attendance module.'})
            flash('Residents are not permitted to use the attendance module.', 'danger')
            return redirect(url_for('staff_attendance.check_in_out'))
            
        if request.is_json:
            data = request.get_json() or {}
            lat = data.get('latitude')
            lng = data.get('longitude')
            accuracy = data.get('accuracy')
        else:
            lat = request.form.get('latitude')
            lng = request.form.get('longitude')
            accuracy = request.form.get('accuracy')
            
        if lat:
            try: lat = float(lat)
            except ValueError: lat = None
        if lng:
            try: lng = float(lng)
            except ValueError: lng = None
        if accuracy:
            try: accuracy = float(accuracy)
            except ValueError: accuracy = None
            
        now_ist = get_ist_now()
        today_ist = now_ist.date()
        
        # Check for active check-in (prevent double check-in)
        active_log = UserAttendance.query.filter_by(
            user_id=current_user.id,
            check_out_time=None
        ).first()
        
        if active_log:
            msg = 'You are already checked in. Please check out first.'
            if request.is_json:
                return jsonify({'success': False, 'message': msg})
            flash(msg, 'warning')
            return redirect(url_for('staff_attendance.check_in_out'))
            
        log_record = UserAttendance(
            user_id=current_user.id,
            tenant_id=current_user.tenant_id,
            date=today_ist,
            check_in_time=now_ist.replace(tzinfo=None),
            check_in_lat=lat,
            check_in_lng=lng,
            check_in_accuracy=accuracy,
            check_in_ip=request.headers.get('X-Forwarded-For', request.remote_addr),
            check_in_device=request.user_agent.string or 'Unknown',
            status='Present'
        )
        
        db.session.add(log_record)
        db.session.commit()
        
        log_activity('Attendance Check-In', f"User: {current_user.username} checked in at {now_ist.strftime('%I:%M %p')}")
        
        msg = 'Successfully checked in!'
        if request.is_json:
            return jsonify({'success': True, 'message': msg})
        flash(msg, 'success')
        return redirect(url_for('staff_attendance.check_in_out'))
    except Exception as e:
        db.session.rollback()
        current_app.logger.error(f"Error during check-in: {e}")
        if request.is_json:
            return jsonify({'success': False, 'message': f"Internal server error: {str(e)}"}), 500
        flash(f"Internal server error: {str(e)}", "danger")
        return redirect(url_for('staff_attendance.check_in_out'))

@staff_attendance_bp.route('/check-out', methods=['POST'])
@csrf.exempt
@login_required
@roles_required('SUPER ADMIN', 'admin', 'Security Guard', 'Staff')
def check_out():
    try:
        if current_user.role.lower() == 'resident':
            if request.is_json:
                return jsonify({'success': False, 'message': 'Residents are not permitted.'})
            flash('Residents are not permitted.', 'danger')
            return redirect(url_for('staff_attendance.check_in_out'))
            
        if request.is_json:
            data = request.get_json() or {}
            lat = data.get('latitude')
            lng = data.get('longitude')
            accuracy = data.get('accuracy')
        else:
            lat = request.form.get('latitude')
            lng = request.form.get('longitude')
            accuracy = request.form.get('accuracy')
            
        if lat:
            try: lat = float(lat)
            except ValueError: lat = None
        if lng:
            try: lng = float(lng)
            except ValueError: lng = None
        if accuracy:
            try: accuracy = float(accuracy)
            except ValueError: accuracy = None
            
        now_ist = get_ist_now()
        
        active_log = UserAttendance.query.filter_by(
            user_id=current_user.id,
            check_out_time=None
        ).order_by(UserAttendance.check_in_time.desc()).first()
        
        if not active_log:
            msg = 'No active check-in session found. Please check in first.'
            if request.is_json:
                return jsonify({'success': False, 'message': msg})
            flash(msg, 'warning')
            return redirect(url_for('staff_attendance.check_in_out'))
            
        active_log.check_out_time = now_ist.replace(tzinfo=None)
        active_log.check_out_lat = lat
        active_log.check_out_lng = lng
        active_log.check_out_accuracy = accuracy
        
        duration = active_log.check_out_time - active_log.check_in_time
        active_log.working_duration_mins = max(0, int(duration.total_seconds() / 60))
        
        db.session.commit()
        
        duration_str = format_duration(active_log.working_duration_mins)
        log_activity('Attendance Check-Out', f"User: {current_user.username} checked out. Duration: {duration_str}")
        
        msg = f"Successfully checked out! Working Hours: {duration_str}"
        if request.is_json:
            return jsonify({'success': True, 'message': msg})
        flash(msg, 'success')
        return redirect(url_for('staff_attendance.check_in_out'))
    except Exception as e:
        db.session.rollback()
        current_app.logger.error(f"Error during check-out: {e}")
        if request.is_json:
            return jsonify({'success': False, 'message': f"Internal server error: {str(e)}"}), 500
        flash(f"Internal server error: {str(e)}", "danger")
        return redirect(url_for('staff_attendance.check_in_out'))

@staff_attendance_bp.route('/log')
@login_required
@roles_required('SUPER ADMIN', 'admin')
def log():
    from app.utils.permissions import has_menu_permission
    if not has_menu_permission('staff_attendance_log'):
        abort(403)
        
    start_date_str = request.args.get('start_date', '')
    end_date_str = request.args.get('end_date', '')
    date_filter = request.args.get('date_filter', '')
    staff_name = request.args.get('staff_name', '').strip()
    user_type = request.args.get('user_type', '')
    category = request.args.get('category', '')
    status = request.args.get('status', '')
    
    categories = ['Maid', 'Housekeeping', 'Electrician', 'Plumber', 'Carpenter', 'Technician', 'Driver', 'Gardner', 'Cleaner', 'Maintenance', 'Vendor', 'Office Staff', 'Other']
    
    return render_template(
        'attendance/log.html',
        categories=categories,
        filters={
            'start_date': start_date_str,
            'end_date': end_date_str,
            'date_filter': date_filter,
            'staff_name': staff_name,
            'user_type': user_type,
            'category': category,
            'status': status
        }
    )

@staff_attendance_bp.route('/api/log-data')
@login_required
@roles_required('SUPER ADMIN', 'admin')
def api_log_data():
    from app.utils.permissions import has_menu_permission
    if not has_menu_permission('staff_attendance_log'):
        return jsonify({'error': 'Unauthorized'}), 403

    draw = request.args.get('draw', 1, type=int)
    start = request.args.get('start', 0, type=int)
    length = request.args.get('length', 10, type=int)
    search_value = request.args.get('search[value]', '').strip()

    start_date_str = request.args.get('start_date')
    end_date_str = request.args.get('end_date')
    date_filter = request.args.get('date_filter', '')
    staff_name = request.args.get('staff_name', '').strip()
    user_type = request.args.get('user_type', '')
    category = request.args.get('category', '')
    status_filter = request.args.get('status', '')

    now_ist = get_ist_now()
    today_ist = now_ist.date()

    if date_filter == 'today':
        start_date = today_ist
        end_date = today_ist
    elif date_filter == 'yesterday':
        start_date = today_ist - timedelta(days=1)
        end_date = today_ist - timedelta(days=1)
    elif date_filter == 'this_week':
        start_date = today_ist - timedelta(days=today_ist.weekday())
        end_date = today_ist
    elif date_filter == 'this_month':
        start_date = date(today_ist.year, today_ist.month, 1)
        end_date = today_ist
    else:
        start_date = datetime.strptime(start_date_str, '%Y-%m-%d').date() if start_date_str else None
        end_date = datetime.strptime(end_date_str, '%Y-%m-%d').date() if end_date_str else None

    if current_user.role in ('SUPER ADMIN', 'admin'):
        query = UserAttendance.query.join(UserAttendance.user).filter(
            User.tenant_id == current_user.tenant_id,
            User.role != 'users',
            User.is_active == True
        )
    else:
        query = UserAttendance.query.join(UserAttendance.user).filter(
            UserAttendance.user_id == current_user.id,
            User.is_active == True
        )

    if staff_name:
        query = query.filter(User.username.like(f"%{staff_name}%") | User.email.like(f"%{staff_name}%"))

    if search_value:
        search_pattern = f'%{search_value}%'
        from sqlalchemy import or_
        query = query.filter(
            or_(
                User.username.like(search_pattern),
                User.role.like(search_pattern),
                User.staff_category.like(search_pattern),
                UserAttendance.status.like(search_pattern)
            )
        )

    if start_date:
        query = query.filter(UserAttendance.date >= start_date)
    if end_date:
        query = query.filter(UserAttendance.date <= end_date)
    if user_type:
        query = query.filter(User.role == user_type)
    if category:
        query = query.filter(User.staff_category == category)
    if status_filter:
        query = query.filter(UserAttendance.status == status_filter)

    if current_user.role in ('SUPER ADMIN', 'admin'):
        total_records = UserAttendance.query.join(UserAttendance.user).filter(
            User.tenant_id == current_user.tenant_id,
            User.role != 'users',
            User.is_active == True
        ).count()
    else:
        total_records = UserAttendance.query.join(UserAttendance.user).filter(
            UserAttendance.user_id == current_user.id,
            User.is_active == True
        ).count()

    filtered_count = query.count()

    col_map = {
        0: UserAttendance.date,
        1: User.employee_id,
        2: User.full_name,
        3: User.role,
        4: User.staff_category,
        5: User.shifts,
        6: UserAttendance.check_in_time,
        7: UserAttendance.check_out_time,
        8: UserAttendance.working_duration_mins,
        9: UserAttendance.status,
    }

    order_col_idx = request.args.get('order[0][column]', 0, type=int)
    order_dir = request.args.get('order[0][dir]', 'desc')
    sort_col = col_map.get(order_col_idx, UserAttendance.date)

    if order_dir == 'asc':
        query = query.order_by(sort_col.asc())
    else:
        query = query.order_by(sort_col.desc())

    logs = query.offset(start).limit(length).all()

    data = []
    for l in logs:
        role_badge = f'<span class="badge {"bg-info" if l.user.role == "Security Guard" else "bg-secondary"}">{l.user.role}</span>'
        
        if l.status == 'Present':
            status_badge = '<span class="badge bg-success">Present</span>'
        elif l.status == 'Half Day':
            status_badge = '<span class="badge bg-warning text-dark">Half Day</span>'
        elif l.status == 'Leave':
            status_badge = '<span class="badge bg-danger">Leave</span>'
        else:
            status_badge = '<span class="badge bg-danger">Absent</span>'

        if l.check_in_lat:
            in_loc = f'<a href="https://www.google.com/maps?q={l.check_in_lat},{l.check_in_lng}" target="_blank" class="text-primary small" title="Accuracy: {l.check_in_accuracy}m"><i class="fa-solid fa-map-location-dot me-1"></i>View</a>'
        else:
            in_loc = 'N/A'

        if l.check_out_lat:
            out_loc = f'<a href="https://www.google.com/maps?q={l.check_out_lat},{l.check_out_lng}" target="_blank" class="text-primary small" title="Accuracy: {l.check_out_accuracy}m"><i class="fa-solid fa-map-location-dot me-1"></i>View</a>'
        else:
            out_loc = 'N/A'

        action_btn = ''
        if current_user.role in ['SUPER ADMIN', 'admin']:
            cin_str = l.check_in_time.strftime('%H:%M') if l.check_in_time else ''
            cout_str = l.check_out_time.strftime('%H:%M') if l.check_out_time else ''
            action_btn = f'<button class="btn btn-light btn-xs border py-0.5 px-2" title="Edit Log" onclick="openEditModal({l.id}, \'{cin_str}\', \'{cout_str}\', \'{l.status}\')"><i class="fa-solid fa-pen text-primary"></i></button>'

        data.append({
            'date': l.date.strftime('%Y-%m-%d'),
            'employee_id': l.user.employee_id or 'N/A',
            'full_name': l.user.full_name or l.user.username,
            'role': role_badge,
            'category': l.user.staff_category or 'N/A',
            'shifts': l.user.shifts or 'N/A',
            'check_in': l.check_in_time.strftime('%I:%M %p') if l.check_in_time else 'N/A',
            'check_out': l.check_out_time.strftime('%I:%M %p') if l.check_out_time else 'In Progress',
            'duration': format_duration(l.working_duration_mins),
            'status': status_badge,
            'check_in_loc': in_loc,
            'check_out_loc': out_loc,
            'user_id': l.user_id,
            'rwa_name': l.tenant.name if l.tenant else 'N/A',
            'created_at': l.created_at.strftime('%Y-%m-%d') if l.created_at else 'N/A',
            'action': action_btn
        })

    return jsonify({
        "draw": draw,
        "recordsTotal": total_records,
        "recordsFiltered": filtered_count,
        "data": data
    })

@staff_attendance_bp.route('/edit/<int:id>', methods=['POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def edit_log(id):
    log = UserAttendance.query.get_or_404(id)
    if log.user.tenant_id != current_user.tenant_id:
        abort(403)
        
    remark = request.form.get('remark', '').strip()
    if not remark:
        flash("Remark is mandatory for editing attendance.", "danger")
        return redirect(url_for('staff_attendance.report'))
        
    check_in_str = request.form.get('check_in_time')
    check_out_str = request.form.get('check_out_time')
    status = request.form.get('status', 'Present')
    
    try:
        if check_in_str:
            cin = datetime.strptime(f"{log.date.strftime('%Y-%m-%d')} {check_in_str}", "%Y-%m-%d %H:%M")
            log.check_in_time = cin
        if check_out_str:
            cout = datetime.strptime(f"{log.date.strftime('%Y-%m-%d')} {check_out_str}", "%Y-%m-%d %H:%M")
            if check_in_str and cout < cin:
                flash("Check-Out time cannot be before Check-In time.", "danger")
                return redirect(url_for('staff_attendance.report'))
            log.check_out_time = cout
        else:
            log.check_out_time = None
            
        if log.check_in_time and log.check_out_time:
            diff = log.check_out_time - log.check_in_time
            log.working_duration_mins = max(0, int(diff.total_seconds() / 60))
        else:
            log.working_duration_mins = None
            
        log.status = status
        log.edit_remark = remark
        log.edited_by_id = current_user.id
        
        db.session.commit()
        log_activity('Attendance Edit', f"Admin {current_user.username} edited log ID: {log.id} for user {log.user.username}. Remark: {remark}")
        flash("Attendance record updated successfully.", "success")
    except Exception as e:
        db.session.rollback()
        flash(f"Error editing attendance: {str(e)}", "danger")
        
    return redirect(url_for('staff_attendance.log'))

@staff_attendance_bp.route('/export-log/<format_type>', methods=['GET'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def export_log(format_type):
    from app.utils.permissions import has_menu_permission
    if not has_menu_permission('staff_attendance_log'):
        abort(403)
    # Same filter logic
    start_date_str = request.args.get('start_date')
    end_date_str = request.args.get('end_date')
    date_filter = request.args.get('date_filter', '')
    staff_name = request.args.get('staff_name', '').strip()
    user_type = request.args.get('user_type', '')
    category = request.args.get('category', '')
    status = request.args.get('status', '')
    
    now_ist = get_ist_now()
    today_ist = now_ist.date()
    
    if date_filter == 'today':
        start_date = today_ist
        end_date = today_ist
    elif date_filter == 'yesterday':
        start_date = today_ist - timedelta(days=1)
        end_date = today_ist - timedelta(days=1)
    elif date_filter == 'this_week':
        start_date = today_ist - timedelta(days=today_ist.weekday())
        end_date = today_ist
    elif date_filter == 'this_month':
        start_date = date(today_ist.year, today_ist.month, 1)
        end_date = today_ist
    else:
        start_date = datetime.strptime(start_date_str, '%Y-%m-%d').date() if start_date_str else None
        end_date = datetime.strptime(end_date_str, '%Y-%m-%d').date() if end_date_str else None
        
    if current_user.role in ('SUPER ADMIN', 'admin'):
        query = UserAttendance.query.join(UserAttendance.user).filter(
            User.tenant_id == current_user.tenant_id,
            User.role != 'users',
            User.is_active == True
        )
    else:
        query = UserAttendance.query.join(UserAttendance.user).filter(
            UserAttendance.user_id == current_user.id,
            User.is_active == True
        )
    
    if start_date:
        query = query.filter(UserAttendance.date >= start_date)
    if end_date:
        query = query.filter(UserAttendance.date <= end_date)
    if staff_name:
        query = query.filter(User.username.like(f"%{staff_name}%") | User.email.like(f"%{staff_name}%"))
    if user_type:
        query = query.filter(User.role == user_type)
    if category:
        query = query.filter(User.staff_category == category)
    if status:
        query = query.filter(UserAttendance.status == status)
        
    logs = query.order_by(UserAttendance.date.desc(), UserAttendance.check_in_time.desc()).all()
    
    headers = [
        'Date', 'Employee ID', 'Full Name', 'User Type', 'Staff Category',
        'Shift', 'Check In', 'Check Out', 'Working Hours',
        'Attendance Status', 'Check In Location', 'Check Out Location',
        'RWA Name', 'Created Date'
    ]
    
    data = []
    for l in logs:
        check_in_loc = f"{l.check_in_lat}, {l.check_in_lng}" if l.check_in_lat else 'N/A'
        check_out_loc = f"{l.check_out_lat}, {l.check_out_lng}" if l.check_out_lat else 'N/A'
        tenant_name = l.tenant.name if l.tenant else 'N/A'
        
        data.append({
            'Date': l.date.strftime('%Y-%m-%d'),
            'Employee ID': l.user.employee_id or 'N/A',
            'Full Name': l.user.full_name or l.user.username,
            'User Type': l.user.role,
            'Staff Category': l.user.staff_category or 'N/A',
            'Shift': l.user.shifts or 'N/A',
            'Check In': l.check_in_time.strftime('%I:%M %p') if l.check_in_time else 'N/A',
            'Check Out': l.check_out_time.strftime('%I:%M %p') if l.check_out_time else 'In Progress',
            'Working Hours': format_duration(l.working_duration_mins),
            'Attendance Status': l.status,
            'Check In Location': check_in_loc,
            'Check Out Location': check_out_loc,
            'User ID': l.user_id,
            'RWA Name': tenant_name,
            'Created Date': l.created_at.strftime('%Y-%m-%d') if l.created_at else 'N/A'
        })
        
    if format_type == 'csv':
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(headers)
        for d in data:
            writer.writerow([d[h] for h in headers])
        
        response = current_app.response_class(
            output.getvalue(),
            mimetype='text/csv',
            headers={"Content-disposition": "attachment; filename=staff_attendance_log.csv"}
        )
        return response
        
    elif format_type == 'excel':
        wb = Workbook()
        ws = wb.active
        ws.title = "Staff Attendance Log"
        ws.append(headers)
        for d in data:
            ws.append([d[h] for h in headers])
            
        output = io.BytesIO()
        wb.save(output)
        output.seek(0)
        return send_file(
            output,
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            as_attachment=True,
            download_name=f"staff_attendance_log_{now_ist.strftime('%Y%m%d')}.xlsx"
        )
        
    elif format_type == 'pdf':
        output = io.BytesIO()
        doc = SimpleDocTemplate(output, pagesize=landscape(letter), rightMargin=15, leftMargin=15, topMargin=15, bottomMargin=15)
        elements = []
        styles = getSampleStyleSheet()
        
        title_style = ParagraphStyle(
            'ReportTitle',
            parent=styles['Heading1'],
            fontSize=14,
            textColor=colors.HexColor('#0284c7'),
            spaceAfter=8
        )
        elements.append(Paragraph("Staff & Guard Daily Attendance Logs", title_style))
        elements.append(Paragraph(f"Generated: {now_ist.strftime('%Y-%m-%d %H:%M:%S')} IST", styles['Normal']))
        elements.append(Spacer(1, 10))
        
        # We select a subset of important columns for the landscape PDF to avoid layout overflow
        pdf_headers = ['Date', 'Employee ID', 'Staff Name', 'User Type', 'Shift', 'Check In', 'Check Out', 'Working Hours', 'Status']
        table_data = [pdf_headers]
        for d in data:
            table_data.append([str(d[h]) for h in pdf_headers])
            
        col_width = (doc.width) / len(pdf_headers)
        col_widths = [col_width] * len(pdf_headers)
        t = Table(table_data, colWidths=col_widths, repeatRows=1)
        
        t.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#0f172a')),
            ('TEXTCOLOR', (0,0), (-1,0), colors.whitesmoke),
            ('ALIGN', (0,0), (-1,-1), 'LEFT'),
            ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'),
            ('FONTSIZE', (0,0), (-1,0), 8),
            ('BOTTOMPADDING', (0,0), (-1,0), 5),
            ('TOPPADDING', (0,0), (-1,0), 5),
            ('BACKGROUND', (0,1), (-1,-1), colors.HexColor('#ffffff')),
            ('ROWBACKGROUNDS', (0,1), (-1,-1), [colors.HexColor('#ffffff'), colors.HexColor('#f8fafc')]),
            ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor('#cbd5e1')),
            ('FONTNAME', (0,1), (-1,-1), 'Helvetica'),
            ('FONTSIZE', (0,1), (-1,-1), 7),
            ('BOTTOMPADDING', (0,1), (-1,-1), 4),
            ('TOPPADDING', (0,1), (-1,-1), 4),
        ]))
        
        elements.append(t)
        doc.build(elements)
        output.seek(0)
        return send_file(
            output,
            mimetype='application/pdf',
            as_attachment=True,
            download_name=f"staff_attendance_log_{now_ist.strftime('%Y%m%d')}.pdf"
        )
        
    flash("Export format not supported.", "danger")
    return redirect(url_for('staff_attendance.log'))


@staff_attendance_bp.route('/report')
@login_required
@roles_required('SUPER ADMIN', 'admin', 'Security Guard', 'Staff')
def report():
    from app.utils.permissions import has_menu_permission
    if not has_menu_permission('staff_attendance_report'):
        abort(403)
        
    start_date_str = request.args.get('start_date', '')
    end_date_str = request.args.get('end_date', '')
    date_filter = request.args.get('date_filter', '')
    staff_name = request.args.get('staff_name', '').strip()
    user_type = request.args.get('user_type', '')
    category = request.args.get('category', '')
    status = request.args.get('status', '')
    
    categories = ['Maid', 'Housekeeping', 'Electrician', 'Plumber', 'Carpenter', 'Technician', 'Driver', 'Gardner', 'Cleaner', 'Maintenance', 'Vendor', 'Office Staff', 'Other']
    
    return render_template(
        'attendance/report.html',
        categories=categories,
        filters={
            'start_date': start_date_str,
            'end_date': end_date_str,
            'date_filter': date_filter,
            'staff_name': staff_name,
            'user_type': user_type,
            'category': category,
            'status': status
        }
    )


@staff_attendance_bp.route('/api/report-data')
@login_required
@roles_required('SUPER ADMIN', 'admin', 'Security Guard', 'Staff')
def api_report_data():
    from app.utils.permissions import has_menu_permission
    if not has_menu_permission('staff_attendance_report'):
        return jsonify({'error': 'Unauthorized'}), 403

    draw = request.args.get('draw', 1, type=int)
    start = request.args.get('start', 0, type=int)
    length = request.args.get('length', 10, type=int)
    search_value = request.args.get('search[value]', '').strip()

    start_date_str = request.args.get('start_date')
    end_date_str = request.args.get('end_date')
    date_filter = request.args.get('date_filter', '')
    staff_name = request.args.get('staff_name', '').strip()
    user_type = request.args.get('user_type', '')
    category = request.args.get('category', '')
    status_filter = request.args.get('status', '')

    now_ist = get_ist_now()
    today_ist = now_ist.date()

    if date_filter == 'today':
        start_date = today_ist
        end_date = today_ist
    elif date_filter == 'yesterday':
        start_date = today_ist - timedelta(days=1)
        end_date = today_ist - timedelta(days=1)
    elif date_filter == 'this_week':
        start_date = today_ist - timedelta(days=today_ist.weekday())
        end_date = today_ist
    elif date_filter == 'this_month':
        start_date = date(today_ist.year, today_ist.month, 1)
        end_date = today_ist
    else:
        start_date = datetime.strptime(start_date_str, '%Y-%m-%d').date() if start_date_str else None
        end_date = datetime.strptime(end_date_str, '%Y-%m-%d').date() if end_date_str else None

    from sqlalchemy import func, case
    
    # Subquery to group by user_id and date
    subquery_base = db.session.query(
        UserAttendance.date.label('date'),
        UserAttendance.user_id.label('user_id'),
        func.min(UserAttendance.check_in_time).label('first_in'),
        func.max(UserAttendance.check_out_time).label('last_out'),
        func.sum(case((UserAttendance.check_out_time == None, 1), else_=0)).label('has_active'),
        func.max(UserAttendance.status).label('consolidated_status')
    ).join(UserAttendance.user)

    if current_user.role in ('SUPER ADMIN', 'admin'):
        subquery = subquery_base.filter(
            User.tenant_id == current_user.tenant_id,
            User.role != 'users',
            User.is_active == True
        )
    else:
        subquery = subquery_base.filter(
            UserAttendance.user_id == current_user.id,
            User.is_active == True
        )

    subquery = subquery.group_by(
        UserAttendance.date,
        UserAttendance.user_id
    ).subquery()

    query = db.session.query(
        subquery.c.date,
        subquery.c.user_id,
        subquery.c.first_in,
        subquery.c.last_out,
        subquery.c.has_active,
        subquery.c.consolidated_status,
        User
    ).join(User, User.id == subquery.c.user_id)

    if staff_name:
        query = query.filter(
            User.username.like(f"%{staff_name}%") | 
            User.email.like(f"%{staff_name}%") | 
            User.full_name.like(f"%{staff_name}%")
        )

    if search_value:
        search_pattern = f'%{search_value}%'
        from sqlalchemy import or_
        query = query.filter(
            or_(
                User.username.like(search_pattern),
                User.full_name.like(search_pattern),
                User.role.like(search_pattern),
                User.staff_category.like(search_pattern),
                subquery.c.consolidated_status.like(search_pattern)
            )
        )

    if start_date:
        query = query.filter(subquery.c.date >= start_date)
    if end_date:
        query = query.filter(subquery.c.date <= end_date)
    if user_type:
        query = query.filter(User.role == user_type)
    if category:
        query = query.filter(User.staff_category == category)
    if status_filter:
        query = query.filter(subquery.c.consolidated_status == status_filter)

    total_records = db.session.query(subquery.c.date).count()
    filtered_count = query.count()

    col_map = {
        0: subquery.c.date,
        1: User.employee_id,
        2: User.full_name,
        3: User.role,
        4: User.staff_category,
        5: User.shifts,
        6: subquery.c.first_in,
        7: subquery.c.last_out,
        8: subquery.c.first_in,
        9: subquery.c.consolidated_status
    }

    order_col_idx = request.args.get('order[0][column]', 0, type=int)
    order_dir = request.args.get('order[0][dir]', 'desc')
    sort_col = col_map.get(order_col_idx, subquery.c.date)

    if order_dir == 'asc':
        query = query.order_by(sort_col.asc())
    else:
        query = query.order_by(sort_col.desc())

    logs = query.offset(start).limit(length).all()

    data = []
    for date_val, user_id, first_in, last_out, has_active, consolidated_status, u in logs:
        role_badge = f'<span class="badge {"bg-info" if u.role == "Security Guard" else "bg-secondary"}">{u.role}</span>'
        
        if consolidated_status == 'Present':
            status_badge = '<span class="badge bg-success">Present</span>'
        elif consolidated_status == 'Half Day':
            status_badge = '<span class="badge bg-warning text-dark">Half Day</span>'
        elif consolidated_status == 'Leave':
            status_badge = '<span class="badge bg-danger">Leave</span>'
        else:
            status_badge = '<span class="badge bg-danger">Absent</span>'

        first_in_str = first_in.strftime('%I:%M %p') if first_in else 'N/A'
        
        if has_active > 0:
            last_out_str = 'In Progress'
            total_duration_str = 'In Progress'
        else:
            last_out_str = last_out.strftime('%I:%M %p') if last_out else 'N/A'
            if first_in and last_out:
                duration_mins = max(0, int((last_out - first_in).total_seconds() / 60))
                total_duration_str = format_duration(duration_mins)
            else:
                total_duration_str = 'N/A'

        data.append({
            'date': date_val.strftime('%Y-%m-%d'),
            'employee_id': u.employee_id or 'N/A',
            'full_name': u.full_name or u.username,
            'role': role_badge,
            'category': u.staff_category or 'N/A',
            'shifts': u.shifts or 'N/A',
            'first_in': first_in_str,
            'last_out': last_out_str,
            'duration': total_duration_str,
            'status': status_badge,
            'rwa_name': u.tenant.name if u.tenant else 'N/A',
            'created_at': date_val.strftime('%Y-%m-%d')
        })

    return jsonify({
        "draw": draw,
        "recordsTotal": total_records,
        "recordsFiltered": filtered_count,
        "data": data
    })


@staff_attendance_bp.route('/export-report/<format_type>')
@login_required
@roles_required('SUPER ADMIN', 'admin')
def export_report(format_type):
    from app.utils.permissions import has_menu_permission
    if not has_menu_permission('staff_attendance_report'):
        abort(403)
        
    start_date_str = request.args.get('start_date')
    end_date_str = request.args.get('end_date')
    date_filter = request.args.get('date_filter', '')
    staff_name = request.args.get('staff_name', '').strip()
    user_type = request.args.get('user_type', '')
    category = request.args.get('category', '')
    status_filter = request.args.get('status', '')

    now_ist = get_ist_now()
    today_ist = now_ist.date()

    if date_filter == 'today':
        start_date = today_ist
        end_date = today_ist
    elif date_filter == 'yesterday':
        start_date = today_ist - timedelta(days=1)
        end_date = today_ist - timedelta(days=1)
    elif date_filter == 'this_week':
        start_date = today_ist - timedelta(days=today_ist.weekday())
        end_date = today_ist
    elif date_filter == 'this_month':
        start_date = date(today_ist.year, today_ist.month, 1)
        end_date = today_ist
    else:
        start_date = datetime.strptime(start_date_str, '%Y-%m-%d').date() if start_date_str else None
        end_date = datetime.strptime(end_date_str, '%Y-%m-%d').date() if end_date_str else None

    from sqlalchemy import func, case
    
    # Subquery to group by user_id and date
    subquery_base = db.session.query(
        UserAttendance.date.label('date'),
        UserAttendance.user_id.label('user_id'),
        func.min(UserAttendance.check_in_time).label('first_in'),
        func.max(UserAttendance.check_out_time).label('last_out'),
        func.sum(case((UserAttendance.check_out_time == None, 1), else_=0)).label('has_active'),
        func.max(UserAttendance.status).label('consolidated_status')
    ).join(UserAttendance.user)

    if current_user.role in ('SUPER ADMIN', 'admin'):
        subquery = subquery_base.filter(
            User.tenant_id == current_user.tenant_id,
            User.role != 'users',
            User.is_active == True
        )
    else:
        subquery = subquery_base.filter(
            UserAttendance.user_id == current_user.id,
            User.is_active == True
        )

    subquery = subquery.group_by(
        UserAttendance.date,
        UserAttendance.user_id
    ).subquery()

    query = db.session.query(
        subquery.c.date,
        subquery.c.user_id,
        subquery.c.first_in,
        subquery.c.last_out,
        subquery.c.has_active,
        subquery.c.consolidated_status,
        User
    ).join(User, User.id == subquery.c.user_id)

    if staff_name:
        query = query.filter(
            User.username.like(f"%{staff_name}%") | 
            User.email.like(f"%{staff_name}%") | 
            User.full_name.like(f"%{staff_name}%")
        )

    if start_date:
        query = query.filter(subquery.c.date >= start_date)
    if end_date:
        query = query.filter(subquery.c.date <= end_date)
    if user_type:
        query = query.filter(User.role == user_type)
    if category:
        query = query.filter(User.staff_category == category)
    if status_filter:
        query = query.filter(subquery.c.consolidated_status == status_filter)

    logs = query.order_by(subquery.c.date.desc(), subquery.c.first_in.desc()).all()
    
    headers = [
        'Date', 'Employee ID', 'Full Name', 'User Type', 'Staff Category',
        'Shift', 'First Check In', 'Last Check Out', 'Working Hours',
        'Attendance Status', 'RWA Name', 'Created Date'
    ]
    
    data = []
    for date_val, user_id, first_in, last_out, has_active, consolidated_status, u in logs:
        first_in_str = first_in.strftime('%I:%M %p') if first_in else 'N/A'
        
        if has_active > 0:
            last_out_str = 'In Progress'
            total_duration_str = 'In Progress'
        else:
            last_out_str = last_out.strftime('%I:%M %p') if last_out else 'N/A'
            if first_in and last_out:
                duration_mins = max(0, int((last_out - first_in).total_seconds() / 60))
                total_duration_str = format_duration(duration_mins)
            else:
                total_duration_str = 'N/A'

        data.append({
            'Date': date_val.strftime('%Y-%m-%d'),
            'Employee ID': u.employee_id or 'N/A',
            'Full Name': u.full_name or u.username,
            'User Type': u.role,
            'Staff Category': u.staff_category or 'N/A',
            'Shift': u.shifts or 'N/A',
            'First Check In': first_in_str,
            'Last Check Out': last_out_str,
            'Working Hours': total_duration_str,
            'Attendance Status': consolidated_status,
            'RWA Name': u.tenant.name if u.tenant else 'N/A',
            'Created Date': date_val.strftime('%Y-%m-%d')
        })
        
    if format_type == 'csv':
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(headers)
        for d in data:
            writer.writerow([d[h] for h in headers])
        
        response = current_app.response_class(
            output.getvalue(),
            mimetype='text/csv',
            headers={"Content-disposition": "attachment; filename=staff_attendance_report.csv"}
        )
        return response
        
    elif format_type == 'excel':
        wb = Workbook()
        ws = wb.active
        ws.title = "Staff Attendance Report"
        ws.append(headers)
        for d in data:
            ws.append([d[h] for h in headers])
            
        output = io.BytesIO()
        wb.save(output)
        output.seek(0)
        return send_file(
            output,
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            as_attachment=True,
            download_name=f"staff_attendance_report_{now_ist.strftime('%Y%m%d')}.xlsx"
        )
        
    elif format_type == 'pdf':
        output = io.BytesIO()
        doc = SimpleDocTemplate(output, pagesize=landscape(letter), rightMargin=15, leftMargin=15, topMargin=15, bottomMargin=15)
        elements = []
        styles = getSampleStyleSheet()
        
        title_style = ParagraphStyle(
            'ReportTitle',
            parent=styles['Heading1'],
            fontSize=14,
            textColor=colors.HexColor('#0284c7'),
            spaceAfter=8
        )
        elements.append(Paragraph("Staff & Guard Daily Attendance Report", title_style))
        elements.append(Paragraph(f"Generated: {now_ist.strftime('%Y-%m-%d %H:%M:%S')} IST", styles['Normal']))
        elements.append(Spacer(1, 10))
        
        pdf_headers = ['Date', 'Employee ID', 'Full Name', 'User Type', 'Shift', 'First Check In', 'Last Check Out', 'Working Hours', 'Attendance Status']
        table_data = [pdf_headers]
        for d in data:
            table_data.append([str(d[h]) for h in pdf_headers])
            
        col_width = (doc.width) / len(pdf_headers)
        col_widths = [col_width] * len(pdf_headers)
        t = Table(table_data, colWidths=col_widths, repeatRows=1)
        
        t.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#0f172a')),
            ('TEXTCOLOR', (0,0), (-1,0), colors.whitesmoke),
            ('ALIGN', (0,0), (-1,-1), 'LEFT'),
            ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'),
            ('FONTSIZE', (0,0), (-1,0), 8),
            ('BOTTOMPADDING', (0,0), (-1,0), 5),
            ('TOPPADDING', (0,0), (-1,0), 5),
            ('BACKGROUND', (0,1), (-1,-1), colors.HexColor('#ffffff')),
            ('ROWBACKGROUNDS', (0,1), (-1,-1), [colors.HexColor('#ffffff'), colors.HexColor('#f8fafc')]),
            ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor('#cbd5e1')),
            ('FONTNAME', (0,1), (-1,-1), 'Helvetica'),
            ('FONTSIZE', (0,1), (-1,-1), 7),
            ('BOTTOMPADDING', (0,1), (-1,-1), 4),
            ('TOPPADDING', (0,1), (-1,-1), 4),
        ]))
        
        elements.append(t)
        doc.build(elements)
        output.seek(0)
        return send_file(
            output,
            mimetype='application/pdf',
            as_attachment=True,
            download_name=f"staff_attendance_report_{now_ist.strftime('%Y%m%d')}.pdf"
        )
        
    flash("Export format not supported.", "danger")
    return redirect(url_for('staff_attendance.report'))
