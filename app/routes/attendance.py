from flask import Blueprint, render_template, redirect, url_for, flash, request, jsonify, abort, current_app, has_request_context, g
from flask_login import login_required, current_user
from app.models import db, Attendance, Facility, Resident, AuditLog, QRCode, Tower, User
from sqlalchemy.orm import joinedload
from app.routes.auth import log_activity
from datetime import datetime, date, time, timedelta, UTC
from app.utils.helpers import sort_towers
from app import csrf
import uuid


attendance_bp = Blueprint('attendance', __name__)

@attendance_bp.route('/')
@login_required
def list_attendance():
    # Build filter maps for selection dropdowns
    facilities = Facility.query.filter_by(status='Active').all()
    towers = Tower.query.filter_by(status='Active').all()
    towers = sort_towers(towers)
    
    filters = {
        'facility_id': request.args.get('facility_id', type=int),
        'date': request.args.get('date'),
        'start_time': request.args.get('start_time'),
        'end_time': request.args.get('end_time'),
        'tower_id': request.args.get('tower_id', type=int),
        'resident_type': request.args.get('resident_type'),
        'source': request.args.get('source')
    }
    
    if current_user.role == 'users':
        if not current_user.resident:
            flash('No resident profile linked to your user account.', 'warning')
            logs = []
        else:
            query = Attendance.query.options(
                joinedload(Attendance.facility),
                joinedload(Attendance.cluster),
                joinedload(Attendance.tower),
                joinedload(Attendance.flat)
            ).filter_by(resident_id=current_user.resident.id, is_active=True)
            if filters['source']:
                query = query.filter(Attendance.attendance_source == filters['source'])
            logs = query.order_by(Attendance.date.desc(), Attendance.check_in.desc()).all()
    else:
        query = Attendance.query.options(
            joinedload(Attendance.facility),
            joinedload(Attendance.resident),
            joinedload(Attendance.cluster),
            joinedload(Attendance.tower),
            joinedload(Attendance.flat)
        ).join(Resident, Attendance.resident_id == Resident.id).filter(Attendance.is_active == True)
        
        if filters['facility_id']:
            query = query.filter(Attendance.facility_id == filters['facility_id'])
            
        if filters['date']:
            try:
                f_date = datetime.strptime(filters['date'], '%Y-%m-%d').date()
                query = query.filter(Attendance.date == f_date)
            except ValueError:
                pass
                
        if filters['start_time']:
            try:
                s_time = datetime.strptime(filters['start_time'], '%H:%M').time()
                query = query.filter(Attendance.check_in >= s_time)
            except ValueError:
                pass
                
        if filters['end_time']:
            try:
                e_time = datetime.strptime(filters['end_time'], '%H:%M').time()
                query = query.filter(Attendance.check_in <= e_time)
            except ValueError:
                pass
                
        if filters['tower_id']:
            query = query.filter(Attendance.tower_id == filters['tower_id'])
            
        if filters['resident_type']:
            query = query.filter(Resident.type == filters['resident_type'])

        if filters['source']:
            query = query.filter(Attendance.attendance_source == filters['source'])
            
        logs = query.order_by(Attendance.date.desc(), Attendance.check_in.desc()).all()
        
    return render_template('attendance/list.html', 
                           logs=logs, 
                           filters=filters,
                           facilities=facilities,
                           towers=towers)


@attendance_bp.route('/export/<format>')
@login_required
def export_attendance(format):
    if current_user.role not in ['SUPER ADMIN', 'admin']:
        abort(403)
        
    facility_id = request.args.get('facility_id', type=int)
    date_str = request.args.get('date')
    start_time_str = request.args.get('start_time')
    end_time_str = request.args.get('end_time')
    tower_id = request.args.get('tower_id', type=int)
    resident_type = request.args.get('resident_type')
    
    query = Attendance.query.options(
        joinedload(Attendance.facility),
        joinedload(Attendance.resident),
        joinedload(Attendance.cluster),
        joinedload(Attendance.tower),
        joinedload(Attendance.flat)
    ).join(Resident, Attendance.resident_id == Resident.id).filter(Attendance.is_active == True)
    
    if facility_id:
        query = query.filter(Attendance.facility_id == facility_id)
    if date_str:
        try:
            f_date = datetime.strptime(date_str, '%Y-%m-%d').date()
            query = query.filter(Attendance.date == f_date)
        except ValueError:
            pass
    if start_time_str:
        try:
            s_time = datetime.strptime(start_time_str, '%H:%M').time()
            query = query.filter(Attendance.check_in >= s_time)
        except ValueError:
            pass
    if end_time_str:
        try:
            e_time = datetime.strptime(end_time_str, '%H:%M').time()
            query = query.filter(Attendance.check_in <= e_time)
        except ValueError:
            pass
    if tower_id:
        query = query.filter(Attendance.tower_id == tower_id)
    if resident_type:
        query = query.filter(Resident.type == resident_type)
        
    results = query.order_by(Attendance.date.desc(), Attendance.check_in.desc()).all()
    
    headers = ['ID', 'Cluster', 'Tower', 'Flat', 'Resident Name', 'Type', 'Facility Name', 'Date', 'Check-In', 'Check-Out', 'Duration (Mins)']
    data = []
    
    for a in results:
        data.append({
            'ID': a.id,
            'Cluster': a.cluster.name,
            'Tower': a.tower.name,
            'Flat': a.flat.flat_number,
            'Resident Name': a.resident.name,
            'Type': a.resident.type,
            'Facility Name': a.facility.name,
            'Date': a.date.strftime('%Y-%m-%d'),
            'Check-In': a.check_in.strftime('%H:%M'),
            'Check-Out': a.check_out.strftime('%H:%M') if a.check_out else 'Active',
            'Duration (Mins)': a.duration_mins if a.duration_mins else 'In Progress'
        })
        
    if format == 'excel':
        from openpyxl import Workbook
        import io
        from flask import send_file
        
        wb = Workbook()
        ws = wb.active
        ws.title = "Attendance Logs"
        ws.append(headers)
        for row in data:
            ws.append([row[h] for h in headers])
            
        output = io.BytesIO()
        wb.save(output)
        output.seek(0)
        return send_file(
            output,
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            as_attachment=True,
            download_name=f"attendance_report_{datetime.now().strftime('%Y%m%d')}.xlsx"
        )
        
    elif format == 'pdf':
        import io
        from flask import send_file
        from reportlab.lib.pagesizes import letter, landscape
        from reportlab.lib import colors
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        
        output = io.BytesIO()
        doc = SimpleDocTemplate(output, pagesize=landscape(letter), rightMargin=20, leftMargin=20, topMargin=20, bottomMargin=20)
        elements = []
        styles = getSampleStyleSheet()
        
        title_style = ParagraphStyle(
            'ReportTitle',
            parent=styles['Heading1'],
            fontSize=16,
            textColor=colors.HexColor('#0284c7'),
            spaceAfter=10
        )
        elements.append(Paragraph("RWA Facility Attendance Logs", title_style))
        elements.append(Paragraph(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", styles['Normal']))
        elements.append(Spacer(1, 10))
        
        table_data = [headers]
        for row in data:
            table_row = [str(row[h]) for h in headers]
            table_data.append(table_row)
            
        col_width = (doc.width) / len(headers)
        col_widths = [col_width] * len(headers)
        t = Table(table_data, colWidths=col_widths, repeatRows=1)
        
        t.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#0f172a')),
            ('TEXTCOLOR', (0,0), (-1,0), colors.whitesmoke),
            ('ALIGN', (0,0), (-1,-1), 'LEFT'),
            ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'),
            ('FONTSIZE', (0,0), (-1,0), 8),
            ('BOTTOMPADDING', (0,0), (-1,0), 6),
            ('TOPPADDING', (0,0), (-1,0), 6),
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
            download_name=f"attendance_report_{datetime.now().strftime('%Y%m%d')}.pdf"
        )
        
    else:
        abort(400)

@attendance_bp.route('/check-in-dashboard')
@login_required
def check_in_dashboard():
    if current_user.role not in ['SUPER ADMIN', 'admin']:
        abort(403)
        
    raw_facilities = Facility.query.filter(Facility.is_active == True, Facility.status == 'Active').order_by(Facility.name).all()
    seen = set()
    facilities = []
    for f in raw_facilities:
        if f.name not in seen:
            seen.add(f.name)
            facilities.append(f)
            
    active_logs = Attendance.query.options(
        joinedload(Attendance.facility),
        joinedload(Attendance.resident),
        joinedload(Attendance.cluster),
        joinedload(Attendance.tower),
        joinedload(Attendance.flat)
    ).filter(Attendance.check_out == None, Attendance.is_active == True).order_by(Attendance.check_in.desc()).all()
    residents = Resident.query.filter_by(status='Active').all()
    
    return render_template('attendance/check_in_dashboard.html', facilities=facilities, active_logs=active_logs, residents=residents)

@attendance_bp.route('/process-check-in', methods=['POST'])
@login_required
def process_check_in():
    if current_user.role not in ['SUPER ADMIN', 'admin']:
        abort(403)
        
    search_term = request.form.get('search_term')
    facility_id = request.form.get('facility_id', type=int)
    
    if not search_term or not facility_id:
        flash('Search term and Facility are required.', 'danger')
        return redirect(url_for('attendance.check_in_dashboard'))
        
    facility = Facility.query.get_or_404(facility_id)
    if facility.status != 'Active' or not facility.is_active:
        flash(f"{facility.name} is currently inactive and not accepting check-ins.", 'danger')
        return redirect(url_for('attendance.check_in_dashboard'))
        
    query = Resident.query.filter_by(is_active=True)
    if search_term.isdigit():
        query = query.filter((Resident.id == int(search_term)) | (Resident.mobile == search_term))
    else:
        query = query.filter((Resident.mobile == search_term) | (Resident.name.like(f"%{search_term}%")))
    resident = query.first()
    
    if not resident:
        flash('Resident not found with that ID, Mobile, or Name.', 'danger')
        return redirect(url_for('attendance.check_in_dashboard'))
        
    if resident.status != 'Active':
        flash(f"Resident {resident.name} profile is currently {resident.status} and cannot check in.", 'danger')
        return redirect(url_for('attendance.check_in_dashboard'))
        
    active_check_in = Attendance.query.filter_by(
        facility_id=facility.id,
        resident_id=resident.id,
        check_out=None,
        is_active=True
    ).first()
    
    if active_check_in:
        flash(f"{resident.name} is already checked in to {facility.name} since {active_check_in.check_in.strftime('%H:%M')}.", 'warning')
        return redirect(url_for('attendance.check_in_dashboard'))
        
        
    now = datetime.now()
    attendance = Attendance(
        facility_id=facility.id,
        resident_id=resident.id,
        cluster_id=resident.cluster_id,
        tower_id=resident.tower_id,
        flat_id=resident.flat_id,
        date=now.date(),
        check_in=now.time(),
        check_out=None,
        duration_mins=None
    )
    db.session.add(attendance)
    db.session.commit()
    
    log_activity('Resident Check-In', f"Resident: {resident.name}, Facility: {facility.name}")
    flash(f"Successfully checked in {resident.name} to {facility.name} at {now.strftime('%H:%M')}.", 'success')
    return redirect(url_for('attendance.check_in_dashboard'))

@attendance_bp.route('/process-check-out/<int:id>', methods=['POST'])
@login_required
def process_check_out(id):
    attendance = Attendance.query.filter_by(id=id, is_active=True).first_or_404()
    
    # Check authorization: Admin/Super Admin or the resident themselves
    is_admin = current_user.role in ['SUPER ADMIN', 'admin']
    is_own_attendance = False
    if current_user.role == 'users' and current_user.resident:
        is_own_attendance = (current_user.resident.id == attendance.resident_id)
        
    if not (is_admin or is_own_attendance):
        abort(403)
        
    if attendance.check_out is not None:
        flash('Resident already checked out.', 'warning')
        if is_admin:
            return redirect(url_for('attendance.check_in_dashboard'))
        else:
            return redirect(url_for('attendance.list_attendance'))
        
    now = datetime.now()
    attendance.check_out = now.time()
    
    start_dt = datetime.combine(attendance.date, attendance.check_in)
    end_dt = datetime.combine(now.date(), now.time())
    diff = end_dt - start_dt
    attendance.duration_mins = max(1, int(diff.total_seconds() / 60))
    
    db.session.commit()
    
    log_activity('Resident Check-Out', f"Resident: {attendance.resident.name}, Facility: {attendance.facility.name}, Duration: {attendance.duration_mins} mins")
    flash(f"Successfully checked out {attendance.resident.name} from {attendance.facility.name}. Total duration: {attendance.duration_mins} minutes.", 'success')
    
    if is_admin:
        return redirect(url_for('attendance.check_in_dashboard'))
    else:
        return redirect(url_for('attendance.list_attendance'))


# Throttle: only run auto-checkout once every 5 minutes (in-memory timestamp)
_last_auto_checkout = datetime(2000, 1, 1)
_AUTO_CHECKOUT_INTERVAL_SECS = 300  # 5 minutes

@attendance_bp.before_app_request
def auto_checkout_users():
    """Automatically check out active facility check-ins after 3 hours, or past 23:59 PM.
    Throttled to run at most once every 5 minutes to avoid hammering the DB on every request."""
    global _last_auto_checkout
    now = datetime.now()

    # Skip if last run was less than 5 minutes ago
    if (now - _last_auto_checkout).total_seconds() < _AUTO_CHECKOUT_INTERVAL_SECS:
        return
    _last_auto_checkout = now

    try:
        from sqlalchemy import func as sqla_func

        three_hours_ago = now - timedelta(hours=3)

        # 1. Bulk 3-Hour Auto Check-Out (single UPDATE, no Python loop)
        three_h_count = Attendance.query.filter(
            Attendance.check_out == None,
            Attendance.is_active == True,
            Attendance.date <= three_hours_ago.date(),
        ).filter(
            # Records whose check-in datetime is >= 3 hours ago
            db.or_(
                Attendance.date < three_hours_ago.date(),
                db.and_(
                    Attendance.date == three_hours_ago.date(),
                    Attendance.check_in <= three_hours_ago.time()
                )
            )
        ).update({
            'check_out': (now).time(),
            'duration_mins': 180
        }, synchronize_session=False)

        if three_h_count > 0:
            log = AuditLog(
                user_id=None, username="System",
                action='Auto Check-Out (3h)',
                ip_address='127.0.0.1',
                details=f"Bulk auto-checked-out {three_h_count} records after 3 hours. Remark: Auto check-out"
            )
            db.session.add(log)
            db.session.commit()

        # 2. Bulk 23:59 PM Midnight Auto Check-Out
        today = now.date()
        midnight_59 = time(23, 59, 0)

        if now.time() < midnight_59:
            date_filter = Attendance.date < today
        else:
            date_filter = Attendance.date <= today

        midnight_59_count = Attendance.query.filter(
            Attendance.check_out == None,
            Attendance.is_active == True,
            date_filter
        ).update({
            'check_out': midnight_59,
            'duration_mins': 180  # safe default; exact calc not possible in bulk
        }, synchronize_session=False)

        if midnight_59_count > 0:
            log = AuditLog(
                user_id=None, username="System",
                action='Auto Check-Out (23:59 PM)',
                ip_address='127.0.0.1',
                details=f"Bulk auto-checked-out {midnight_59_count} records at 23:59 PM. Remark: Auto check-out"
            )
            db.session.add(log)
            db.session.commit()

    except Exception as e:
        print(f"Error during auto check-out request hook: {e}")
        db.session.rollback()

@attendance_bp.route('/qr-manager')
@login_required
def qr_manager():
    if current_user.role not in ['SUPER ADMIN', 'admin']:
        abort(403)
    
    facilities = Facility.query.filter_by(status='Active').all()
    active_qrs = {q.facility_id: q for q in QRCode.query.options(joinedload(QRCode.facility)).filter_by(is_active=True, status='Active', user_id=None).all()}
    qr_history = QRCode.query.options(joinedload(QRCode.facility)).filter_by(user_id=None).order_by(QRCode.created_at.desc()).limit(100).all()
    
    return render_template('attendance/qr_manager.html', 
                           facilities=facilities, 
                           active_qrs=active_qrs, 
                           qr_history=qr_history)

@attendance_bp.route('/qr-generate/<int:facility_id>', methods=['POST'])
@login_required
def qr_generate(facility_id):
    if current_user.role not in ['SUPER ADMIN', 'admin']:
        abort(403)
        
    facility = Facility.query.get_or_404(facility_id)
    if facility.status != 'Active':
        flash('Cannot generate QR code for an inactive facility.', 'danger')
        return redirect(url_for('attendance.qr_manager'))
        
    # Deactivate previous active QR codes for this facility
    previous_qrs = QRCode.query.filter_by(facility_id=facility.id, is_active=True, status='Active', user_id=None).all()
    for pq in previous_qrs:
        pq.is_active = False
        pq.status = 'Regenerated'
        pq.updated_at = datetime.now(UTC).replace(tzinfo=None)
        pq.updated_by = current_user.id
        
    # Generate new unique token
    token = str(uuid.uuid4())
    new_qr = QRCode(
        facility_id=facility.id,
        qr_token=token,
        status='Active',
        is_active=True,
        created_by=current_user.id
    )
    db.session.add(new_qr)
    db.session.commit()
    
    log_activity('QR Code Generated', f"Facility: {facility.name}, Token: {token}")
    flash(f"Successfully generated new QR Code for {facility.name}.", 'success')
    return redirect(url_for('attendance.qr_manager'))

@attendance_bp.route('/qr-delete/<int:qr_id>', methods=['POST'])
@login_required
def qr_delete(qr_id):
    if current_user.role not in ['SUPER ADMIN', 'admin']:
        abort(403)
        
    qr_code = QRCode.query.get_or_404(qr_id)
    if qr_code.status == 'Active':
        qr_code.is_active = False
        qr_code.status = 'Deleted'
        qr_code.deleted_at = datetime.now(UTC).replace(tzinfo=None)
        qr_code.updated_by = current_user.id
        db.session.commit()
        
        log_activity('QR Code Deleted', f"Facility: {qr_code.facility.name}, Token: {qr_code.qr_token}")
        flash(f"Successfully deleted/deactivated the QR Code for {qr_code.facility.name}.", 'success')
    else:
        flash('QR Code is already inactive.', 'warning')
        
    return redirect(url_for('attendance.qr_manager'))

@attendance_bp.route('/scan-qr')
@login_required
def scan_qr_page():
    return render_template('attendance/resident_scan.html')

@attendance_bp.route('/scan/<qr_token>', methods=['GET'])
def scan_landing(qr_token):
    # Requirement: Only authenticated users can scan QR codes. If not, redirect to login
    if not current_user.is_authenticated:
        flash('Please login to check in using the QR code.', 'info')
        return redirect(url_for('auth.login', next=request.url))
        
    if current_user.role != 'users':
        flash('Only residents can check in using QR codes.', 'warning')
        return redirect(url_for('main.dashboard'))
        
    # Query active QR code
    qr_code = QRCode.query.filter_by(qr_token=qr_token, is_active=True, status='Active', user_id=None).first()
    if not qr_code:
        flash('Invalid, expired, or deleted QR code. Access denied.', 'danger')
        return redirect(url_for('main.dashboard'))
        
    facility = qr_code.facility
    if facility.status != 'Active':
        flash(f'{facility.name} is currently inactive and not accepting check-ins.', 'danger')
        return redirect(url_for('main.dashboard'))
        
    resident = current_user.resident
    if not resident:
        flash('No resident profile linked to your user account. Please contact admin.', 'danger')
        return redirect(url_for('main.dashboard'))
        
    if resident.status != 'Active':
        flash('Your resident profile is inactive. Access denied.', 'danger')
        return redirect(url_for('main.dashboard'))
        
    # Check if resident has active check-in at this facility
    active_check_in = Attendance.query.filter_by(
        facility_id=facility.id,
        resident_id=resident.id,
        check_out=None,
        is_active=True
    ).first()
    
    if active_check_in:
        flash(f'You are already checked in to {facility.name} since {active_check_in.check_in.strftime("%H:%M")}.', 'warning')
        return redirect(url_for('main.dashboard'))
        
    # Check duplicate scan limit (e.g. 10 minutes)
    recent_check_in = Attendance.query.filter_by(
        resident_id=resident.id,
        facility_id=facility.id,
        date=datetime.now().date(),
        is_active=True
    ).order_by(Attendance.check_in.desc()).first()
    
    if recent_check_in:
        recent_dt = datetime.combine(recent_check_in.date, recent_check_in.check_in)
        time_diff = datetime.now() - recent_dt
        if time_diff.total_seconds() / 60 < current_app.config.get('QR_DUPLICATE_WINDOW_MINS', 10):
            flash('Duplicate check-in detected. Please wait at least 10 minutes between check-ins.', 'danger')
            return redirect(url_for('main.dashboard'))
        
    # Process Check-In
    now = datetime.now()
    attendance = Attendance(
        facility_id=facility.id,
        resident_id=resident.id,
        cluster_id=resident.cluster_id,
        tower_id=resident.tower_id,
        flat_id=resident.flat_id,
        date=now.date(),
        check_in=now.time(),
        check_out=None,
        duration_mins=None
    )
    db.session.add(attendance)
    db.session.commit()
    
    log_activity('Resident QR Check-In', f"Resident: {resident.name}, Facility: {facility.name}")
    flash(f"You have successfully Checked in {facility.name} as per database.", 'success')
    return redirect(url_for('main.dashboard'))

@attendance_bp.route('/api/scan', methods=['POST'])
@csrf.exempt
@login_required
def api_scan():
    """JSON endpoint — CSRF exempted because it is protected by session-based
    @login_required and the caller sends the session cookie. The X-CSRFToken
    header is not validated by Flask-WTF for JSON content-type requests."""
    try:
        data = request.get_json(force=True, silent=True) or {}
    except Exception:
        data = {}

    qr_token = data.get('qr_token', '').strip()

    # Support scanning the full URL (e.g. https://…/attendance/scan/<token>)
    if qr_token and '/attendance/scan/' in qr_token:
        qr_token = qr_token.split('/attendance/scan/')[-1].strip()

    if not qr_token:
        return jsonify({'success': False, 'message': 'No QR token found in scan. Please try again.'}), 400

    # Validate active QR code
    qr_code = QRCode.query.filter_by(qr_token=qr_token, is_active=True, status='Active', user_id=None).first()
    if not qr_code:
        return jsonify({'success': False, 'message': 'Invalid, expired, or deleted QR code. Please contact admin.'}), 400

    facility = qr_code.facility
    if facility.status != 'Active':
        return jsonify({'success': False, 'message': f'{facility.name} is currently inactive and not accepting check-ins.'}), 400

    # Only residents (role=users) can self-check-in via QR
    if current_user.role != 'users':
        return jsonify({'success': False, 'message': 'Only resident users can self check-in via QR code.'}), 403

    resident = getattr(current_user, 'resident', None)
    if not resident:
        return jsonify({'success': False, 'message': 'No resident profile is linked to your account. Please contact admin.'}), 400

    if resident.status != 'Active':
        return jsonify({'success': False, 'message': 'Your resident profile is inactive. Please contact admin.'}), 400

    # Check if already checked in (no checkout yet)
    active_check_in = Attendance.query.filter_by(
        facility_id=facility.id,
        resident_id=resident.id,
        check_out=None,
        is_active=True
    ).first()
    if active_check_in:
        return jsonify({'success': False,
                        'message': f'You are already checked in to {facility.name} since {active_check_in.check_in.strftime("%H:%M")}.'}), 400

    # Duplicate scan guard (configurable window, default 10 min)
    recent_check_in = Attendance.query.filter_by(
        resident_id=resident.id,
        facility_id=facility.id,
        date=datetime.now().date(),
        is_active=True
    ).order_by(Attendance.check_in.desc()).first()

    if recent_check_in:
        recent_dt = datetime.combine(recent_check_in.date, recent_check_in.check_in)
        time_diff = datetime.now() - recent_dt
        window = current_app.config.get('QR_DUPLICATE_WINDOW_MINS', 10)
        if time_diff.total_seconds() / 60 < window:
            return jsonify({'success': False,
                            'message': f'Duplicate check-in detected. Please wait {window} minutes between scans.'}), 400

    # Create attendance record
    now = datetime.now()
    attendance = Attendance(
        facility_id=facility.id,
        resident_id=resident.id,
        cluster_id=resident.cluster_id,
        tower_id=resident.tower_id,
        flat_id=resident.flat_id,
        date=now.date(),
        check_in=now.time(),
        check_out=None,
        duration_mins=None
    )
    db.session.add(attendance)
    db.session.commit()

    log_activity('Resident QR Check-In', f"Resident: {resident.name}, Facility: {facility.name}")
    return jsonify({
        'success': True,
        'message': f'You have successfully Checked in to {facility.name}.'
    })


@attendance_bp.route('/user-qr-manager')
@login_required
def user_qr_manager():
    if current_user.role not in ['SUPER ADMIN', 'admin']:
        abort(403)
        
    facilities = Facility.query.filter_by(status='Active').all()
    # Find all active residents with linked user accounts
    residents = Resident.query.options(joinedload(Resident.user)).filter(Resident.user_id != None, Resident.status == 'Active').order_by(Resident.name).all()
    
    # Map active QRs by user_id
    active_qrs = QRCode.query.options(
        joinedload(QRCode.user).joinedload(User.resident),
        joinedload(QRCode.facility)
    ).filter(QRCode.user_id != None, QRCode.is_active == True, QRCode.status == 'Active').all()
    active_qr_map = {}
    for q in active_qrs:
        if q.user and q.user.resident and q.user.resident.status == 'Active':
            active_qr_map[q.user_id] = q
    
    # Fetch history of user QR codes
    qr_history = QRCode.query.options(
        joinedload(QRCode.user).joinedload(User.resident),
        joinedload(QRCode.facility)
    ).filter(QRCode.user_id != None).order_by(QRCode.created_at.desc()).limit(100).all()
    
    return render_template('attendance/user_qr_manager.html',
                           facilities=facilities,
                           residents=residents,
                           active_qr_map=active_qr_map,
                           qr_history=qr_history)


@attendance_bp.route('/my-qr-codes')
@login_required
def my_qr_codes():
    resident = current_user.resident
    if not resident:
        flash('No resident profile linked to your user account.', 'warning')
        return redirect(url_for('main.dashboard'))
        
    # Get active QR code for this user
    active_qr = QRCode.query.filter_by(user_id=current_user.id, is_active=True, status='Active').first()
    
    return render_template('attendance/my_qr_codes.html',
                           active_qr=active_qr,
                           resident=resident)


@attendance_bp.route('/user-qr-generate', methods=['POST'])
@login_required
def user_qr_generate():
    # If the user is a resident OR if no user_id is posted (self-generation from my-qr-codes), use current user's ID
    if current_user.role == 'users' or not request.form.get('user_id'):
        user_id = current_user.id
    else:
        user_id = request.form.get('user_id', type=int)
        
    if not user_id:
        flash('User is required.', 'danger')
        if current_user.role in ['SUPER ADMIN', 'admin']:
            return redirect(url_for('attendance.user_qr_manager'))
        else:
            return redirect(url_for('attendance.my_qr_codes'))
            
    # Verify User and Resident
    from app.models import User
    user = User.query.get_or_404(user_id)
    resident = user.resident
    if not resident:
        flash('No resident profile linked to this user account.', 'danger')
        if current_user.role in ['SUPER ADMIN', 'admin']:
            return redirect(url_for('attendance.user_qr_manager'))
        else:
            return redirect(url_for('attendance.my_qr_codes'))
            
    if resident.status != 'Active' or user.status != 'Active':
        flash('Resident profile is inactive.', 'danger')
        if current_user.role in ['SUPER ADMIN', 'admin']:
            return redirect(url_for('attendance.user_qr_manager'))
        else:
            return redirect(url_for('attendance.my_qr_codes'))
            
    # Deactivate previous active QR codes for this user
    previous_qrs = QRCode.query.filter_by(user_id=user.id, is_active=True, status='Active').all()
    if previous_qrs:
        if current_user.role == 'users' and not current_user.allow_qr_regen:
            flash('You already have an active access pass. Regeneration is locked unless permitted by an administrator.', 'danger')
            return redirect(url_for('attendance.my_qr_codes'))
            
        for pq in previous_qrs:
            pq.is_active = False
            pq.status = 'Regenerated'
            pq.updated_at = datetime.now(UTC).replace(tzinfo=None)
            pq.updated_by = current_user.id
            
    # To satisfy DB constraint, assign the first active facility in the system
    facility = Facility.query.filter_by(status='Active').first()
    if not facility:
        facility = Facility.query.first()
    if not facility:
        flash('No facilities available to link the QR code to. Please contact an administrator.', 'danger')
        if current_user.role in ['SUPER ADMIN', 'admin']:
            return redirect(url_for('attendance.user_qr_manager'))
        else:
            return redirect(url_for('attendance.my_qr_codes'))
            
    # Generate new unique token
    token = str(uuid.uuid4())
    expires_at = datetime.now(UTC).replace(tzinfo=None) + timedelta(days=365) # 1 year validity
    new_qr = QRCode(
        facility_id=facility.id,
        user_id=user.id,
        qr_token=token,
        status='Active',
        is_active=True,
        expires_at=expires_at,
        created_by=current_user.id
    )
    db.session.add(new_qr)
    
    # Reset allow_qr_regen flag once code is regenerated/generated
    user.allow_qr_regen = False
    
    db.session.commit()
    
    log_activity('User QR Code Generated', f"Resident: {resident.name}, Token: {token}")
    flash(f"Successfully generated new QR Code for {resident.name}.", 'success')
    
    if current_user.role in ['SUPER ADMIN', 'admin']:
        return redirect(url_for('attendance.user_qr_manager'))
    else:
        return redirect(url_for('attendance.my_qr_codes'))


@attendance_bp.route('/user-qr-revoke/<int:qr_id>', methods=['POST'])
@login_required
def user_qr_revoke(qr_id):
    if current_user.role not in ['SUPER ADMIN', 'admin']:
        abort(403)
        
    qr_code = QRCode.query.get_or_404(qr_id)
    if qr_code.status == 'Active':
        qr_code.is_active = False
        qr_code.status = 'Deleted'
        qr_code.deleted_at = datetime.now(UTC).replace(tzinfo=None)
        qr_code.updated_by = current_user.id
        db.session.commit()
        
        resident_name = qr_code.user.resident.name if (qr_code.user and qr_code.user.resident) else "Unknown"
        log_activity('User QR Code Revoked', f"Resident: {resident_name}, Token: {qr_code.qr_token}")
        flash(f"Successfully revoked the QR Code for {resident_name}.", 'success')
    else:
        flash('QR Code is already inactive.', 'warning')
        
    return redirect(url_for('attendance.user_qr_manager'))


@attendance_bp.route('/permit-regen/<int:user_id>', methods=['POST'])
@login_required
def permit_regen(user_id):
    if current_user.role not in ['SUPER ADMIN', 'admin']:
        abort(403)
        
    user = User.query.get_or_404(user_id)
    action = request.form.get('action', 'permit')
    
    if action == 'permit':
        user.allow_qr_regen = True
        flash(f"Permitted QR regeneration for {user.username}.", 'success')
        log_activity('Permitted QR Regeneration', f"User: {user.username}")
    else:
        user.allow_qr_regen = False
        flash(f"Revoked QR regeneration permission for {user.username}.", 'warning')
        log_activity('Revoked QR Regeneration Permission', f"User: {user.username}")
        
    db.session.commit()
    return redirect(url_for('attendance.user_qr_manager'))


@attendance_bp.route('/admin-scan')
@login_required
def admin_scan():
    if current_user.role not in ['SUPER ADMIN', 'admin']:
        abort(403)
    raw_facilities = Facility.query.filter(Facility.is_active == True, Facility.status == 'Active').order_by(Facility.name).all()
    seen = set()
    facilities = []
    for f in raw_facilities:
        if f.name not in seen:
            seen.add(f.name)
            facilities.append(f)
    return render_template('attendance/admin_scan.html', facilities=facilities)


@attendance_bp.route('/api/admin-scan', methods=['POST'])
@csrf.exempt
@login_required
def api_admin_scan():
    if current_user.role not in ['SUPER ADMIN', 'admin']:
        return jsonify({'success': False, 'message': 'Unauthorized action.'}), 403
        
    try:
        data = request.get_json(force=True, silent=True) or {}
    except Exception:
        data = {}
        
    qr_token = data.get('qr_token', '').strip()
    
    # Support scanning full URL if scanner scans the whole URL
    if qr_token and '/attendance/scan/' in qr_token:
        qr_token = qr_token.split('/attendance/scan/')[-1].strip()
        
    if not qr_token:
        return jsonify({'success': False, 'message': 'No QR token found in scan. Please try again.'}), 400
        
    # Validate active QR code
    qr_code = QRCode.query.filter(QRCode.qr_token == qr_token, QRCode.is_active == True, QRCode.status == 'Active').first()
    if not qr_code:
        return jsonify({'success': False, 'message': 'Invalid, expired, or deleted QR code.'}), 400
        
    # Check that this is a User QR code
    if qr_code.user_id is None:
        return jsonify({'success': False, 'message': 'This is a Facility QR Code. Please scan a Resident QR Code.'}), 400
        
    # Verify expiration (expires_at)
    if qr_code.expires_at and qr_code.expires_at < datetime.now(UTC).replace(tzinfo=None):
        # Update status as expired
        qr_code.is_active = False
        qr_code.status = 'Expired'
        db.session.commit()
        return jsonify({'success': False, 'message': 'This QR Code has expired.'}), 400
        
    # Require facility_id from payload explicitly
    facility_id = data.get('facility_id')
    if not facility_id:
        return jsonify({'success': False, 'message': 'Please select a facility/gate before scanning.'}), 400
        
    facility = db.session.get(Facility, facility_id)
        
    if not facility or facility.status != 'Active' or not facility.is_active:
        return jsonify({'success': False, 'message': 'Selected facility is inactive or not found.'}), 400
        
    user = qr_code.user
    if not user or user.status != 'Active':
        return jsonify({'success': False, 'message': 'User profile is inactive.'}), 400
        
    resident = getattr(user, 'resident', None)
    if not resident or resident.status != 'Active':
        return jsonify({'success': False, 'message': 'Resident profile is inactive or not found.'}), 400
        
    # Check if resident is already checked in (no checkout yet) to this facility
    active_check_in = Attendance.query.filter_by(
        facility_id=facility.id,
        resident_id=resident.id,
        check_out=None,
        is_active=True
    ).first()
    
    if active_check_in:
        return jsonify({
            'success': False,
            'message': f'{resident.name} is already checked in to {facility.name} since {active_check_in.check_in.strftime("%H:%M")}.'
        }), 400
        
    # Duplicate scan window check (10 min)
    recent_check_in = Attendance.query.filter_by(
        resident_id=resident.id,
        facility_id=facility.id,
        date=datetime.now().date(),
        is_active=True
    ).order_by(Attendance.check_in.desc()).first()
    
    if recent_check_in:
        recent_dt = datetime.combine(recent_check_in.date, recent_check_in.check_in)
        time_diff = datetime.now() - recent_dt
        window = current_app.config.get('QR_DUPLICATE_WINDOW_MINS', 10)
        if time_diff.total_seconds() / 60 < window:
            return jsonify({
                'success': False,
                'message': f'Duplicate check-in. Please wait {window} minutes between scans.'
            }), 400
            
    # Process Check-In
    now = datetime.now()
    attendance = Attendance(
        facility_id=facility.id,
        resident_id=resident.id,
        cluster_id=resident.cluster_id,
        tower_id=resident.tower_id,
        flat_id=resident.flat_id,
        date=now.date(),
        check_in=now.time(),
        check_out=None,
        duration_mins=None
    )
    db.session.add(attendance)
    db.session.commit()
    
    log_activity('Resident QR Check-In (Admin Scan)', f"Admin: {current_user.username}, Resident: {resident.name}, Facility: {facility.name}")
    
    return jsonify({
        'success': True,
        'message': f'Check-In Successful!\n\nResident: {resident.name}\nTower: {resident.tower.name}, Flat: {resident.flat.flat_number}\nFacility: {facility.name}\nTime: {now.strftime("%H:%M:%S")}'
    })


@attendance_bp.route('/qr-id-card')
@login_required
def qr_id_card():
    if current_user.role not in ['SUPER ADMIN', 'admin']:
        abort(403)
        
    user_id = request.args.get('user_id', type=int)
    facility_id = request.args.get('facility_id', type=int)
    
    qr_code = None
    resident = None
    facility = None
    
    if user_id:
        user = db.session.get(User, user_id, options=[joinedload(User.resident).joinedload(Resident.tower), joinedload(User.resident).joinedload(Resident.flat)])
        if user:
            resident = user.resident
        qr_code = QRCode.query.filter_by(user_id=user_id, is_active=True, status='Active').first()
        if facility_id:
            facility = db.session.get(Facility, facility_id)
        elif qr_code:
            facility = qr_code.facility
        else:
            facility = Facility.query.filter_by(status='Active').first()
        
    # List all users to let admin choose
    residents = Resident.query.options(
        joinedload(Resident.user),
        joinedload(Resident.tower),
        joinedload(Resident.flat)
    ).filter(Resident.user_id != None, Resident.status == 'Active').order_by(Resident.name).all()
    facilities = Facility.query.filter_by(status='Active').all()
    
    return render_template('attendance/qr_id_card.html',
                           qr_code=qr_code,
                           resident=resident,
                           facility=facility,
                           residents=residents,
                           facilities=facilities)


def generate_id_card_pdf(resident, facility, qr_code, default_cluster):
    import io
    from reportlab.lib import colors
    from reportlab.pdfgen import canvas
    from reportlab.graphics.shapes import Drawing
    from reportlab.graphics.barcode.qr import QrCodeWidget
    
    # Custom vertical page size (320 x 480 points)
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=(320, 480))
    width, height = 320, 480
    
    # 1. Header bar
    c.setFillColor(colors.HexColor('#0f172a')) # Dark Slate
    c.rect(0, height - 55, width, 55, fill=True, stroke=False)
    
    # Header Accent line
    c.setFillColor(colors.HexColor('#0284c7')) # Primary blue
    c.rect(0, height - 57, width, 2, fill=True, stroke=False)
    
    # Header Text
    cluster_name = default_cluster.name.upper() if default_cluster else 'CLUSTER RWA'
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(15, height - 25, cluster_name)
    
    c.setFillColor(colors.HexColor('#94a3b8')) # Light Slate
    c.setFont("Helvetica-Bold", 6)
    c.drawString(15, height - 38, "FACILITY ACCESS CARD")
    
    # Simple building graphics on header right
    c.setFillColor(colors.white)
    c.rect(width - 40, height - 35, 12, 18, fill=True, stroke=False)
    c.rect(width - 25, height - 30, 8, 13, fill=True, stroke=False)
    c.rect(width - 48, height - 25, 6, 8, fill=True, stroke=False)
    
    # 2. Avatar Section
    c.setFillColor(colors.HexColor('#0284c7')) # Primary
    c.circle(160, height - 110, 30, fill=True, stroke=False)
    # Circle border
    c.setStrokeColor(colors.white)
    c.setLineWidth(2)
    c.circle(160, height - 110, 30, fill=False, stroke=True)
    
    # Letter inside circle
    name_initial = resident.name[0].upper() if resident.name else 'R'
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 22)
    c.drawCentredString(160, height - 118, name_initial)
    
    # UID Badge
    c.setFillColor(colors.HexColor('#0f172a')) # Dark Slate
    c.roundRect(160 - 55, height - 165, 110, 18, 4, fill=True, stroke=False)
    
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 8)
    c.drawCentredString(160, height - 159, f"UID: RES-{resident.id:04d}")
    
    # 3. Middle section: Resident details
    details = [
        ("Resident Name:", resident.name, colors.HexColor('#0f172a')),
        ("Authorized Facility:", facility.name, colors.HexColor('#0284c7')),
        ("Tower / Flat:", f"Tower {resident.tower.name} - Flat {resident.flat.flat_number}", colors.HexColor('#0f172a')),
        ("Validity Date:", qr_code.display_expiry.strftime('%Y-%m-%d'), colors.HexColor('#ef4444'))
    ]
    
    y = height - 195
    c.setLineWidth(1)
    for label, val, val_color in details:
        # Draw label
        c.setFillColor(colors.HexColor('#64748b')) # Muted Slate
        c.setFont("Helvetica-Bold", 7.5)
        c.drawString(15, y, label.upper())
        
        # Draw value
        c.setFillColor(val_color)
        c.setFont("Helvetica-Bold", 9)
        c.drawRightString(305, y, val)
        
        y -= 20
        
    # Dashed line
    c.setStrokeColor(colors.HexColor('#e2e8f0'))
    c.setDash(2, 2)
    c.line(15, height - 275, width - 15, height - 275)
    c.setDash() # Reset dash
    
    # 4. Bottom section: QR Code
    c.setFillColor(colors.white)
    c.setStrokeColor(colors.HexColor('#e2e8f0'))
    c.rect(160 - 45, height - 380, 90, 90, fill=True, stroke=True)
    
    # QR Widget
    qr = QrCodeWidget(qr_code.qr_token)
    qr.barWidth = 80
    qr.barHeight = 80
    d = Drawing(80, 80)
    d.add(qr)
    d.drawOn(c, 160 - 40, height - 375)
    
    # 5. Footer bar
    c.setFillColor(colors.HexColor('#0f172a')) # Dark Slate
    c.rect(0, 0, width, 20, fill=True, stroke=False)
    
    c.setFillColor(colors.HexColor('#94a3b8')) # Light slate
    c.setFont("Helvetica-Bold", 6)
    c.drawCentredString(160, 7, "POWERED BY CLUSTER SYSTEMS SYSTEM SECURED")
    
    c.showPage()
    c.save()
    buffer.seek(0)
    return buffer


@attendance_bp.route('/qr-id-card/download')
@login_required
def qr_id_card_download():
    if current_user.role not in ['SUPER ADMIN', 'admin']:
        abort(403)
        
    if not user_id:
        flash('Invalid parameters for ID Card download.', 'danger')
        return redirect(url_for('attendance.qr_id_card'))
        
    from app.models import User, Cluster
    user = User.query.get_or_404(user_id)
    resident = user.resident
    
    qr_code = QRCode.query.filter_by(user_id=user_id, is_active=True, status='Active').first()
    if facility_id:
        facility = Facility.query.get_or_404(facility_id)
    elif qr_code:
        facility = qr_code.facility
    else:
        facility = Facility.query.filter_by(status='Active').first()
        
    if not resident or not qr_code or not facility:
        flash('No active pass found to generate ID Card PDF.', 'danger')
        return redirect(url_for('attendance.qr_id_card', user_id=user_id))
        
    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)
    default_cluster_query = Cluster.query.filter_by(is_default=True)
    if tenant_id:
        default_cluster_query = default_cluster_query.filter_by(tenant_id=tenant_id)
    default_cluster = default_cluster_query.first()
    
    buffer = generate_id_card_pdf(resident, facility, qr_code, default_cluster)
    
    from flask import send_file
    safe_name = resident.name.replace(' ', '_')
    safe_fac = facility.name.replace(' ', '_')
    return send_file(
        buffer,
        as_attachment=True,
        download_name=f"AccessCard_{safe_name}_{safe_fac}.pdf",
        mimetype='application/pdf'
    )


@attendance_bp.route('/qr-id-card/send-email', methods=['POST'])
@login_required
def qr_id_card_email():
    if current_user.role not in ['SUPER ADMIN', 'admin']:
        abort(403)
        
    user_id = request.form.get('user_id', type=int)
    facility_id = request.form.get('facility_id', type=int)
    recipient_email = request.form.get('recipient_email')
    subject = request.form.get('subject') or request.form.get('email_subject')
    body = request.form.get('body') or request.form.get('email_body')
    
    if not user_id or not recipient_email or not subject or not body:
        flash('All email composition fields are required.', 'danger')
        return redirect(url_for('attendance.qr_id_card', user_id=user_id))
        
    from app.models import User, Cluster
    user = User.query.get_or_404(user_id)
    resident = user.resident
    
    qr_code = QRCode.query.filter_by(user_id=user_id, is_active=True, status='Active').first()
    if facility_id:
        facility = Facility.query.get_or_404(facility_id)
    elif qr_code:
        facility = qr_code.facility
    else:
        facility = Facility.query.filter_by(status='Active').first()
        
    if not resident or not qr_code or not facility:
        flash('No active pass found to generate ID Card PDF.', 'danger')
        return redirect(url_for('attendance.qr_id_card', user_id=user_id))
        
    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)
    default_cluster_query = Cluster.query.filter_by(is_default=True)
    if tenant_id:
        default_cluster_query = default_cluster_query.filter_by(tenant_id=tenant_id)
    default_cluster = default_cluster_query.first()
    
    # 1. Generate PDF in memory
    try:
        buffer = generate_id_card_pdf(resident, facility, qr_code, default_cluster)
        pdf_bytes = buffer.getvalue()
    except Exception as e:
        flash(f'Failed to generate ID Card PDF: {str(e)}', 'danger')
        return redirect(url_for('attendance.qr_id_card', user_id=user_id, facility_id=facility_id))
        
    # 2. Dispatch Email
    from app.utils.email import send_system_email
    safe_name = resident.name.replace(' ', '_')
    safe_fac = facility.name.replace(' ', '_')
    attachment_filename = f"AccessCard_{safe_name}_{safe_fac}.pdf"
    
    # Convert body plain text newlines to html line breaks for email formatting
    html_body = body.replace('\n', '<br>')
    
    try:
        send_system_email(
            recipient_email=recipient_email,
            subject=subject,
            html_body=html_body,
            attachment_bytes=pdf_bytes,
            attachment_filename=attachment_filename
        )
        log_activity('Email ID Card', f"Sent ID Card for Resident: {resident.name}, Facility: {facility.name} to {recipient_email}")
        flash(f'Access ID card successfully dispatched to {recipient_email}!', 'success')
    except Exception as e:
        log_activity('Email ID Card Error', f"Failed sending to {recipient_email}: {str(e)}")
        flash(f'Email delivery failed: {str(e)}', 'danger')
        
    return redirect(url_for('attendance.qr_id_card', user_id=user_id, facility_id=facility_id))


@attendance_bp.route('/delete/<int:id>', methods=['POST'])
@login_required
def delete_attendance(id):
    if current_user.role not in ['SUPER ADMIN', 'admin']:
        abort(403)
        
    attendance = Attendance.query.filter_by(id=id, is_active=True).first_or_404()
    attendance.is_active = False
    attendance.deleted_at = datetime.now(UTC).replace(tzinfo=None)
    attendance.updated_by = current_user.id
    
    db.session.commit()
    log_activity('Delete Attendance Log', f"ID: {attendance.id}, Resident ID: {attendance.resident_id}, Facility ID: {attendance.facility_id}")
    flash(f"Successfully deleted attendance record {attendance.id}.", 'success')
    return redirect(url_for('attendance.list_attendance'))


@attendance_bp.route('/delete-bulk', methods=['POST'])
@login_required
def delete_bulk_attendance():
    if current_user.role not in ['SUPER ADMIN', 'admin']:
        abort(403)
        
    ids = request.form.getlist('selected_ids')
    if not ids:
        ids_str = request.form.get('ids')
        if ids_str:
            ids = [int(x.strip()) for x in ids_str.split(',') if x.strip().isdigit()]
            
    if not ids:
        flash('No attendance records selected for deletion.', 'warning')
        return redirect(url_for('attendance.list_attendance'))
        
    try:
        ids = [int(i) for i in ids]
    except ValueError:
        flash('Invalid attendance record IDs selected.', 'danger')
        return redirect(url_for('attendance.list_attendance'))
        
    now = datetime.now(UTC).replace(tzinfo=None)
    uid = current_user.id
    
    count = Attendance.query.filter(Attendance.id.in_(ids), Attendance.is_active == True).update(
        {
            'is_active': False,
            'deleted_at': now,
            'updated_by': uid
        },
        synchronize_session=False
    )
    db.session.commit()
    
    if count > 0:
        log_activity('Bulk Delete Attendance Logs', f"IDs: {ids}")
        flash(f"Successfully deleted {count} attendance records.", 'success')
    else:
        flash('No active attendance records were deleted.', 'warning')
        
    return redirect(url_for('attendance.list_attendance'))
