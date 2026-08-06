from flask import Blueprint, render_template, redirect, url_for, flash, request, jsonify, abort, g
from flask_login import login_required, current_user
from app.models import db, Booking, Facility, Resident, AuditLog
from app import csrf
from sqlalchemy.orm import joinedload
from app.forms import BookingForm
from app.routes.auth import log_activity
from datetime import datetime, date, time, UTC

bookings_bp = Blueprint('bookings', __name__)

@bookings_bp.route('/')
@login_required
def list_bookings():
    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)
    if current_user.role == 'users':
        if not current_user.resident:
            flash('No resident profile linked to your user account.', 'warning')
            bookings = []
        else:
            query = Booking.query.options(
                joinedload(Booking.facility),
                joinedload(Booking.cluster),
                joinedload(Booking.tower),
                joinedload(Booking.flat)
            ).filter_by(resident_id=current_user.resident.id)
            if tenant_id:
                query = query.filter_by(tenant_id=tenant_id)
            bookings = query.order_by(Booking.booking_date.desc()).all()
    else:
        query = Booking.query.options(
            joinedload(Booking.facility),
            joinedload(Booking.resident),
            joinedload(Booking.cluster),
            joinedload(Booking.tower),
            joinedload(Booking.flat)
        ).filter(Booking.is_active.is_not(False))
        if tenant_id:
            query = query.filter_by(tenant_id=tenant_id)
        bookings = query.order_by(Booking.booking_date.desc()).all()
        
    active_bookings = [b for b in bookings if b.status in ['Approved', 'Pending']]
    cancelled_bookings = [b for b in bookings if b.status == 'Cancelled']
    
    # Sort active_bookings: Pending first, then date descending, then time ascending
    active_bookings.sort(key=lambda x: (
        0 if x.status == 'Pending' else 1,
        x.booking_date.toordinal() * -1,
        x.start_time
    ))
    
    form = BookingForm()
    facility_query = Facility.query.filter_by(status='Active', is_bookable=True)
    if tenant_id:
        facility_query = facility_query.filter_by(tenant_id=tenant_id)
    form.facility_id.choices = [(f.id, f"{f.name} (Max Capacity: {f.capacity})") for f in facility_query.all()]
    
    resident_query = Resident.query.filter_by(status='Active')
    if tenant_id:
        resident_query = resident_query.filter_by(tenant_id=tenant_id)
    residents = resident_query.all() if current_user.role != 'users' else []
    
    return render_template(
        'bookings/list.html',
        active_bookings=active_bookings,
        cancelled_bookings=cancelled_bookings,
        form=form,
        residents=residents
    )

@bookings_bp.route('/calendar')
@login_required
def booking_calendar():
    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)
    facility_query = Facility.query.filter_by(status='Active', is_bookable=True)
    if tenant_id:
        facility_query = facility_query.filter_by(tenant_id=tenant_id)
    facilities = facility_query.all()
    return render_template('bookings/calendar.html', facilities=facilities)

def mask_property(val_str):
    if not val_str:
        return ""
    if len(val_str) <= 2:
        return '*' * len(val_str)
    return val_str[0] + '*' * (len(val_str) - 2) + val_str[-1]

def mask_name(val_str):
    if not val_str:
        return ""
    parts = val_str.split()
    if len(parts) > 1:
        return mask_property(parts[0]) + " " + mask_property(" ".join(parts[1:]))
    else:
        return val_str[:2] + '*' * (len(val_str) - 2)

@bookings_bp.route('/events')
@login_required
def get_events():
    start_str = request.args.get('start')
    end_str = request.args.get('end')
    facility_id = request.args.get('facility_id', type=int)
    
    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)
    query = Booking.query.filter(Booking.status.in_(['Approved', 'Pending']))
    if tenant_id:
        query = query.filter(Booking.tenant_id == tenant_id)
    
    if start_str:
        start_date = datetime.fromisoformat(start_str.split('T')[0]).date()
        query = query.filter(Booking.booking_date >= start_date)
    if end_str:
        end_date = datetime.fromisoformat(end_str.split('T')[0]).date()
        query = query.filter(Booking.booking_date <= end_date)
    if facility_id:
        query = query.filter(Booking.facility_id == facility_id)
        
    bookings = query.options(
        joinedload(Booking.facility),
        joinedload(Booking.resident),
        joinedload(Booking.cluster),
        joinedload(Booking.tower),
        joinedload(Booking.flat)
    ).all()
    events = []
    
    is_resident = (current_user.role == 'users')
    logged_in_resident_id = current_user.resident.id if (is_resident and current_user.resident) else None
    
    for b in bookings:
        start_dt = datetime.combine(b.booking_date, b.start_time).isoformat()
        end_dt = datetime.combine(b.booking_date, b.end_time).isoformat()
        
        need_mask = is_resident and (b.resident_id != logged_in_resident_id)
        
        res_name = b.resident.name if b.resident else 'N/A'
        cluster_name = b.cluster.name if b.cluster else 'N/A'
        tower_name = b.tower.name if b.tower else 'N/A'
        flat_number = b.flat.flat_number if b.flat else 'N/A'
        doc_path = b.document_path
        
        if need_mask:
            res_name = mask_name(res_name)
            cluster_name = mask_property(cluster_name)
            tower_name = mask_property(tower_name)
            flat_number = mask_property(flat_number)
            doc_path = None
            
        events.append({
            'id': b.id,
            'title': f"{b.facility.name if b.facility else 'Facility'} – {res_name}",
            'start': start_dt,
            'end': end_dt,
            'extendedProps': {
                'facility': b.facility.name if b.facility else 'Facility',
                'facility_id': b.facility_id,
                'resident': res_name,
                'cluster': cluster_name,
                'tower': tower_name,
                'floor': '—',
                'flat': flat_number,
                'guests': b.guests_count,
                'status': b.status,
                'remarks': b.remarks or 'N/A',
                'event_name': b.event_name,
                'document_path': doc_path
            }
        })
        
    return jsonify(events)


@bookings_bp.route('/create', methods=['GET', 'POST'])
@login_required
def create_booking():
    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)
    form = BookingForm()
    
    facility_query = Facility.query.filter_by(status='Active', is_bookable=True)
    if tenant_id:
        facility_query = facility_query.filter_by(tenant_id=tenant_id)
    form.facility_id.choices = [(f.id, f"{f.name} (Max Capacity: {f.capacity})") for f in facility_query.all()]
    
    if request.method == 'GET':
        fac_id = request.args.get('facility_id', type=int)
        date_str = request.args.get('date')
        if fac_id:
            form.facility_id.data = fac_id
        if date_str:
            try:
                form.booking_date.data = datetime.fromisoformat(date_str).date()
            except ValueError:
                pass
    
    if form.validate_on_submit():
        if current_user.role == 'users':
            if not current_user.resident:
                flash('Only registered residents with a profile can book facilities.', 'danger')
                return redirect(url_for('bookings.list_bookings'))
            resident = current_user.resident
        else:
            res_id = request.form.get('resident_id', type=int)
            if not res_id:
                flash('Please select a resident to book on behalf of.', 'danger')
                resident_query = Resident.query.filter_by(status='Active')
                if tenant_id:
                    resident_query = resident_query.filter_by(tenant_id=tenant_id)
                residents = resident_query.all()
                return render_template('bookings/booking_form.html', form=form, residents=residents, title="Request Booking")
            resident = db.session.get(Resident, res_id)
            if not resident:
                flash('Selected resident not found.', 'danger')
                return redirect(url_for('bookings.list_bookings'))

        facility_id = form.facility_id.data
        b_date = form.booking_date.data
        
        # Backend validation: only admin/super admin can book past dates
        if current_user.role not in ('SUPER ADMIN', 'admin') and b_date < date.today():
            flash('Booking for a past date is only allowed for Admin and Super Admin users.', 'danger')
            return redirect(url_for('bookings.list_bookings'))
            
        slot_type = form.slot_type.data
        
        facility = db.session.get(Facility, facility_id)
        if not facility:
            flash('Invalid facility selected.', 'danger')
            return redirect(url_for('bookings.list_bookings'))
            
        if slot_type == 'First Half':
            s_time = facility.first_half_start
            e_time = facility.first_half_end
            applied_charge = facility.first_half_charge if facility.first_half_charge is not None else facility.booking_charges
        elif slot_type == 'Second Half':
            s_time = facility.second_half_start
            e_time = facility.second_half_end
            applied_charge = facility.second_half_charge if facility.second_half_charge is not None else facility.booking_charges
        elif slot_type == 'Full Day':
            s_time = facility.full_day_start
            e_time = facility.full_day_end
            applied_charge = facility.full_day_charge if facility.full_day_charge is not None else facility.booking_charges
        else:
            flash('Invalid slot selected.', 'danger')
            return redirect(url_for('bookings.list_bookings'))
        
        if applied_charge is None:
            applied_charge = 0.0
            
        if not s_time or not e_time:
            flash('Facility slot timings are not fully configured. Please contact the administrator.', 'danger')
            return redirect(url_for('bookings.list_bookings'))
        
        if s_time >= e_time:
            flash('Facility slot configuration error: End time must be after start time.', 'danger')
            resident_query = Resident.query.filter_by(status='Active')
            if tenant_id:
                resident_query = resident_query.filter_by(tenant_id=tenant_id)
            residents = resident_query.all() if current_user.role != 'users' else []
            return render_template('bookings/booking_form.html', form=form, residents=residents, title="Request Booking")

        overlap = Booking.query.filter(
            Booking.facility_id == facility_id,
            Booking.booking_date == b_date,
            Booking.status.in_(['Approved', 'Pending']),
            Booking.start_time < e_time,
            Booking.end_time > s_time
        ).first()
        
        if overlap:
            flash(f"Slot conflict! This facility is already booked/requested from {overlap.start_time.strftime('%H:%M')} to {overlap.end_time.strftime('%H:%M')} on {overlap.booking_date}.", 'danger')
            resident_query = Resident.query.filter_by(status='Active')
            if tenant_id:
                resident_query = resident_query.filter_by(tenant_id=tenant_id)
            residents = resident_query.all() if current_user.role != 'users' else []
            return render_template('bookings/booking_form.html', form=form, residents=residents, title="Request Booking")

        # Handle document file upload if present
        import os
        from werkzeug.utils import secure_filename
        import uuid
        from flask import current_app
        
        document_file = request.files.get('document')
        document_filename = None
        if document_file and document_file.filename != '':
            ext = document_file.filename.rsplit('.', 1)[-1].lower()
            if ext not in ['jpg', 'jpeg', 'png', 'webp', 'pdf']:
                flash('Only image files (JPG, JPEG, PNG, WebP) and PDF files are allowed as attachments.', 'danger')
                resident_query = Resident.query.filter_by(status='Active')
                if tenant_id:
                    resident_query = resident_query.filter_by(tenant_id=tenant_id)
                residents = resident_query.all() if current_user.role != 'users' else []
                return render_template('bookings/booking_form.html', form=form, residents=residents, title="Request Booking")
                
            unique_filename = f"booking_{uuid.uuid4().hex}.{ext}"
            upload_dir = os.path.join(current_app.config['UPLOAD_FOLDER'], 'bookings')
            if not os.path.exists(upload_dir):
                os.makedirs(upload_dir)
            document_file.save(os.path.join(upload_dir, unique_filename))
            document_filename = unique_filename

        booking = Booking(
            facility_id=facility_id,
            resident_id=resident.id,
            cluster_id=resident.cluster_id,
            tower_id=resident.tower_id,
            flat_id=resident.flat_id,
            event_name=form.event_name.data,
            booking_date=b_date,
            start_time=s_time,
            end_time=e_time,
            slot_type=slot_type,
            applied_charge=applied_charge,
            guests_count=form.guests_count.data or 0,
            status='Pending Payment',
            payment_status='Unpaid',
            remarks=form.remarks.data,
            document_path=document_filename,
            tenant_id=tenant_id
        )
        db.session.add(booking)
        db.session.commit()
        
        # Initiate Universal Payment Gateway Transaction
        from app.models import PaymentTransaction, PaymentGatewayConfig
        active_gw = PaymentGatewayConfig.query.filter_by(status='Active').first()
        gw_name = active_gw.gateway_name if active_gw else 'Universal_Gateway'

        txn_ref = f"TXN-FAC-{datetime.now(UTC).strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:6].upper()}"
        payment_txn = PaymentTransaction(
            transaction_ref=txn_ref,
            module_name='Facility Booking',
            reference_id=str(booking.id),
            gateway_name=gw_name,
            gateway_order_id=f"ORD-{uuid.uuid4().hex[:10].upper()}",
            amount=float(applied_charge) if applied_charge else 0.0,
            payment_method='Universal Gateway',
            status='Pending',
            user_id=current_user.id,
            resident_id=resident.id,
            tenant_id=tenant_id
        )
        db.session.add(payment_txn)
        db.session.commit()

        log_activity('Created Facility Booking', f"Facility: {booking.facility.name}, Date: {booking.booking_date}, Txn: {txn_ref}")
        
        # If facility charge > 0, auto-redirect to Universal Payment Gateway
        if applied_charge and float(applied_charge) > 0:
            flash(f"Booking request submitted for {booking.facility.name}. Please complete payment verification below.", 'info')
            return redirect(url_for('payments.checkout_gateway', transaction_ref=txn_ref))
        else:
            # Free facility booking auto-approves
            booking.status = 'Approved'
            booking.payment_status = 'Paid'
            payment_txn.status = 'Paid'
            db.session.commit()
            flash(f"Facility booking for {booking.facility.name} confirmed successfully!", 'success')
            return redirect(url_for('bookings.list_bookings'))

    resident_query = Resident.query.filter_by(status='Active')
    if tenant_id:
        resident_query = resident_query.filter_by(tenant_id=tenant_id)
    residents = resident_query.all() if current_user.role != 'users' else []
    return render_template('bookings/booking_form.html', form=form, residents=residents, title="Request Booking")

def send_booking_approval_email(booking, approved_by):
    if not booking.resident or not booking.resident.email:
        return
        
    from datetime import datetime, date
    start_dt = datetime.combine(date.today(), booking.start_time)
    end_dt = datetime.combine(date.today(), booking.end_time)
    duration = end_dt - start_dt
    hours = duration.total_seconds() / 3600
    duration_str = f"{hours:.1f} hours" if hours % 1 != 0 else f"{int(hours)} hours"
    
    booking_date_str = booking.created_at.strftime('%Y-%m-%d %H:%M:%S') if booking.created_at else datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    event_date_str = booking.booking_date.strftime('%Y-%m-%d')
    time_slot_str = f"{booking.start_time.strftime('%H:%M')} - {booking.end_time.strftime('%H:%M')}"
    approval_time_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    
    html_body = f"""
    <html>
    <head>
        <style>
            body {{
                font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
                color: #334155;
                background-color: #f8fafc;
                margin: 0;
                padding: 0;
            }}
            .container {{
                max-width: 600px;
                margin: 30px auto;
                background-color: #ffffff;
                border-radius: 12px;
                overflow: hidden;
                box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.1), 0 2px 4px -1px rgba(0, 0, 0, 0.06);
                border: 1px solid #e2e8f0;
            }}
            .header {{
                background: linear-gradient(135deg, #4f46e5, #7c3aed);
                padding: 30px;
                text-align: center;
                color: #ffffff;
            }}
            .header h1 {{
                margin: 0;
                font-size: 24px;
                font-weight: 700;
                letter-spacing: -0.025em;
            }}
            .header p {{
                margin: 5px 0 0 0;
                font-size: 14px;
                opacity: 0.9;
            }}
            .content {{
                padding: 30px;
            }}
            .greeting {{
                font-size: 16px;
                font-weight: 600;
                margin-bottom: 15px;
            }}
            .message {{
                font-size: 15px;
                line-height: 1.6;
                margin-bottom: 25px;
            }}
            .table-container {{
                border: 1px solid #e2e8f0;
                border-radius: 8px;
                overflow: hidden;
                margin-bottom: 25px;
            }}
            table {{
                width: 100%;
                border-collapse: collapse;
            }}
            th, td {{
                padding: 12px 16px;
                font-size: 14px;
                text-align: left;
            }}
            th {{
                background-color: #f1f5f9;
                color: #475569;
                font-weight: 600;
                width: 40%;
                border-bottom: 1px solid #e2e8f0;
                border-right: 1px solid #e2e8f0;
            }}
            td {{
                color: #0f172a;
                border-bottom: 1px solid #e2e8f0;
            }}
            tr:last-child th, tr:last-child td {{
                border-bottom: none;
            }}
            .footer {{
                background-color: #f8fafc;
                padding: 20px;
                text-align: center;
                font-size: 12px;
                color: #64748b;
                border-top: 1px solid #e2e8f0;
            }}
            .badge {{
                display: inline-block;
                padding: 2px 8px;
                font-size: 12px;
                font-weight: 600;
                color: #15803d;
                background-color: #dcfce7;
                border-radius: 9999px;
            }}
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <h1>Clubhouse RWA</h1>
                <p>Facilities Management Society Portal</p>
            </div>
            <div class="content">
                <div class="greeting">Dear Mr./Ms. {booking.resident.name},</div>
                <div class="message">
                    We are pleased to inform you that your facility booking request has been <strong>approved</strong>. Below is a detailed summary of your approved reservation:
                </div>
                <div class="table-container">
                    <table>
                        <tr>
                            <th>Booking ID</th>
                            <td>#{booking.id}</td>
                        </tr>
                        <tr>
                            <th>Facility Name</th>
                            <td>{booking.facility.name}</td>
                        </tr>
                        <tr>
                            <th>Event Name</th>
                            <td>{booking.event_name}</td>
                        </tr>
                        <tr>
                            <th>Booking Date</th>
                            <td>{booking_date_str}</td>
                        </tr>
                        <tr>
                            <th>Event Date</th>
                            <td>{event_date_str}</td>
                        </tr>
                        <tr>
                            <th>Time Slot</th>
                            <td>{time_slot_str}</td>
                        </tr>
                        <tr>
                            <th>Duration</th>
                            <td>{duration_str}</td>
                        </tr>
                        <tr>
                            <th>Number of Guests</th>
                            <td>{booking.guests_count}</td>
                        </tr>
                        <tr>
                            <th>Property / Flat Number</th>
                            <td>Flat {booking.flat.flat_number} ({booking.tower.name}, {booking.cluster.name})</td>
                        </tr>
                        <tr>
                            <th>Booking Status</th>
                            <td><span class="badge">Approved</span></td>
                        </tr>
                        <tr>
                            <th>Approved By</th>
                            <td>{approved_by}</td>
                        </tr>
                        <tr>
                            <th>Approval Date & Time</th>
                            <td>{approval_time_str}</td>
                        </tr>
                        <tr>
                            <th>Remarks</th>
                            <td>{booking.remarks or 'N/A'}</td>
                        </tr>
                    </table>
                </div>
                <div class="message">
                    Please ensure you adhere to the society rules and guidelines during the event. For any queries, please reach out to the management office.
                </div>
            </div>
            <div class="footer">
                &copy; 2026 Clubhouse Cluster RWA. All rights reserved.
            </div>
        </div>
    </body>
    </html>
    """
    
    from app.utils.email import send_system_email
    try:
        send_system_email(
            recipient_email=booking.resident.email,
            subject=f"Booking Request Approved — ID #{booking.id}",
            html_body=html_body
        )
    except Exception as e:
        print(f"[Approval Email Send Error]: {e}")

@bookings_bp.route('/approve/<int:id>', methods=['POST'])
@login_required
def approve_booking(id):
    if current_user.role not in ['SUPER ADMIN', 'admin']:
        abort(403)
        
    booking = Booking.query.get_or_404(id)
    booking.status = 'Approved'
    db.session.commit()
    
    # Send HTML notification email to resident
    send_booking_approval_email(booking, current_user.username)
    
    log_activity('Approve Booking', f"Booking ID: {booking.id}, Facility: {booking.facility.name}")
    flash('Booking approved successfully!', 'success')
    return redirect(url_for('bookings.list_bookings'))

@bookings_bp.route('/cancel/<int:id>', methods=['POST'])
@login_required
def cancel_booking(id):
    if current_user.role not in ['SUPER ADMIN', 'admin']:
        abort(403)
        
    booking = Booking.query.get_or_404(id)
    
    remark = request.form.get('remarks')
    if not remark or not remark.strip():
        flash('Cancellation remark is required.', 'danger')
        return redirect(url_for('bookings.list_bookings'))
        
    booking.status = 'Cancelled'
    booking.remarks = remark.strip()
    db.session.commit()
    
    log_activity('Cancel Booking', f"Booking ID: {booking.id}, Facility: {booking.facility.name}, Remark: {booking.remarks}")
    flash('Booking cancelled successfully!', 'success')
    return redirect(url_for('bookings.list_bookings'))


import io
from flask import send_file
try:
    from reportlab.pdfgen import canvas
    from reportlab.lib.pagesizes import letter
except ImportError:
    pass

def number_to_words(number):
    try:
        num = int(round(number))
        units = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine"]
        teens = ["Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"]
        tens = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]
        
        if num == 0:
            return "Zero Rupees Only"
            
        def convert(n):
            if n < 10:
                return units[n]
            elif n < 20:
                return teens[n - 10]
            elif n < 100:
                return tens[n // 10] + (" " + units[n % 10] if n % 10 != 0 else "")
            elif n < 1000:
                return units[n // 100] + " Hundred" + (" " + convert(n % 100) if n % 100 != 0 else "")
            elif n < 100000:
                return convert(n // 1000) + " Thousand" + (" " + convert(n % 1000) if n % 1000 != 0 else "")
            elif n < 10000000:
                return convert(n // 100000) + " Lakh" + (" " + convert(n % 100000) if n % 100000 != 0 else "")
            else:
                return convert(n // 10000000) + " Crore" + (" " + convert(n % 10000000) if n % 10000000 != 0 else "")
                
        return convert(num) + " Rupees Only"
    except Exception:
        return f"INR {number:.2f} Only"


@bookings_bp.route('/receipt/<int:id>')
@login_required
def download_receipt(id):
    from app.models import Tenant, PaymentTransaction
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas
    import io
    from flask import send_file

    booking = Booking.query.options(
        joinedload(Booking.facility),
        joinedload(Booking.resident),
        joinedload(Booking.cluster),
        joinedload(Booking.tower),
        joinedload(Booking.flat)
    ).filter_by(id=id).first()
    if not booking:
        abort(404)
    
    if current_user.role == 'users' and booking.resident_id != current_user.resident.id:
        abort(403)
        
    if booking.status != 'Approved':
        flash('Receipts are only available for approved bookings.', 'warning')
        return redirect(url_for('bookings.list_bookings'))
        
    # Fetch Tenant / RWA Information
    tenant = None
    if hasattr(booking, 'tenant_id') and booking.tenant_id:
        tenant = db.session.get(Tenant, booking.tenant_id)
        
    rwa_name = (tenant.society_name or tenant.name) if tenant else "RESIDENT WELFARE ASSOCIATION (RWA)"
    rwa_reg = f"Reg. No: {tenant.registration_number}" if (tenant and tenant.registration_number) else "Reg. No: RWA-REG/2026/01"
    rwa_gst = f"GSTIN: {tenant.gst_number}" if (tenant and tenant.gst_number) else "GSTIN: EXEMPT"
    
    rwa_addr_parts = []
    if tenant:
        if tenant.address: rwa_addr_parts.append(tenant.address)
        if tenant.city: rwa_addr_parts.append(tenant.city)
        if tenant.state: rwa_addr_parts.append(tenant.state)
        if tenant.pin_code: rwa_addr_parts.append(tenant.pin_code)
    rwa_address = ", ".join(rwa_addr_parts) if rwa_addr_parts else "Central Clubhouse & Community Complex"
    
    rwa_contact = f"Phone: {tenant.mobile or '+91-9876543210'}  |  Email: {tenant.email or 'admin@rwa.org'}" if tenant else "Contact: RWA Facility Management Desk"

    # Fetch Payment Transaction details if available
    txn = PaymentTransaction.query.filter_by(reference_id=str(booking.id), module_name='Facility Booking').order_by(PaymentTransaction.id.desc()).first()
    txn_ref = txn.transaction_ref if txn else f"TXN-FAC-{booking.id:04d}"
    payment_mode = txn.payment_method if (txn and txn.payment_method) else "Online Transfer / UPI"

    # Calculate Charges
    charges = booking.facility.booking_charges or 0.0
    deposit = float(booking.facility.deposit or 0.0)
    applied_charge = float(booking.applied_charge) if booking.applied_charge is not None else float(charges)
    total_amount = applied_charge + deposit

    # Generate PDF in memory using ReportLab Canvas & Styling
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=letter)
    width, height = letter

    # Top Brand Color Bar
    c.setFillColor(colors.HexColor('#0f172a')) # Dark Navy
    c.rect(0, height - 12, width, 12, fill=1, stroke=0)

    # 1. RWA HEADER SECTION
    c.setFillColor(colors.HexColor('#1e3a8a')) # Royal Navy Blue
    c.setFont("Helvetica-Bold", 16)
    c.drawString(40, height - 42, rwa_name.upper())

    c.setFillColor(colors.HexColor('#475569'))
    c.setFont("Helvetica-Bold", 10)
    c.drawString(40, height - 58, "OFFICIAL FACILITY BOOKING RECEIPT & ACKNOWLEDGEMENT")

    c.setFont("Helvetica", 8.5)
    c.setFillColor(colors.HexColor('#64748b'))
    c.drawString(40, height - 72, f"{rwa_reg}   •   {rwa_gst}")
    c.drawString(40, height - 84, f"Address: {rwa_address}")
    c.drawString(40, height - 96, rwa_contact)

    # Divider Line
    c.setStrokeColor(colors.HexColor('#cbd5e1'))
    c.setLineWidth(1)
    c.line(40, height - 106, width - 40, height - 106)

    # 2. RECEIPT META & STATUS BADGE BOX
    box_top = height - 116
    c.setFillColor(colors.HexColor('#f8fafc'))
    c.setStrokeColor(colors.HexColor('#e2e8f0'))
    c.roundRect(40, box_top - 48, width - 80, 48, 4, fill=1, stroke=1)

    c.setFillColor(colors.HexColor('#0f172a'))
    c.setFont("Helvetica-Bold", 9)
    c.drawString(52, box_top - 18, f"RECEIPT NO:")
    c.setFont("Helvetica", 9)
    c.drawString(125, box_top - 18, f"REC-2026-{booking.id:05d}")

    c.setFont("Helvetica-Bold", 9)
    c.drawString(52, box_top - 36, f"DATE ISSUED:")
    c.setFont("Helvetica", 9)
    date_issued_str = booking.created_at.strftime('%d %b %Y, %I:%M %p') if booking.created_at else datetime.now(UTC).strftime('%d %b %Y')
    c.drawString(125, box_top - 36, date_issued_str)

    c.setFont("Helvetica-Bold", 9)
    c.drawString(270, box_top - 18, f"PAYMENT REF:")
    c.setFont("Helvetica", 9)
    c.drawString(345, box_top - 18, str(txn_ref))

    c.setFont("Helvetica-Bold", 9)
    c.drawString(270, box_top - 36, f"PAYMENT MODE:")
    c.setFont("Helvetica", 9)
    c.drawString(345, box_top - 36, str(payment_mode))

    # Green Paid Badge
    c.setFillColor(colors.HexColor('#166534')) # Dark Green
    c.roundRect(width - 155, box_top - 38, 103, 26, 4, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 9)
    c.drawCentredString(width - 103.5, box_top - 27, "PAID & CONFIRMED")

    # 3. BILLED TO (RESIDENT) & FACILITY DETAILS (2-COLUMN GRID)
    info_top = box_top - 62

    # Left Column: Billed To
    c.setFillColor(colors.HexColor('#1e293b'))
    c.setFont("Helvetica-Bold", 10)
    c.drawString(40, info_top, "BILLED TO (RESIDENT / APPLICANT)")

    c.setFont("Helvetica-Bold", 9.5)
    c.setFillColor(colors.HexColor('#0f172a'))
    c.drawString(40, info_top - 16, booking.resident.name if booking.resident else "N/A")

    c.setFont("Helvetica", 8.5)
    c.setFillColor(colors.HexColor('#475569'))
    unit_str = f"Flat {booking.flat.flat_number}, {booking.tower.name}, {booking.cluster.name}" if (booking.flat and booking.tower and booking.cluster) else "Resident Unit"
    c.drawString(40, info_top - 30, f"Unit Address: {unit_str}")
    c.drawString(40, info_top - 43, f"Mobile: {booking.resident.mobile if booking.resident else 'N/A'}")
    c.drawString(40, info_top - 56, f"Email: {booking.resident.email if booking.resident else 'N/A'}")

    # Right Column: Booking & Event
    c.setFillColor(colors.HexColor('#1e293b'))
    c.setFont("Helvetica-Bold", 10)
    c.drawString(320, info_top, "FACILITY & EVENT SCHEDULE")

    c.setFont("Helvetica-Bold", 9.5)
    c.setFillColor(colors.HexColor('#0f172a'))
    c.drawString(320, info_top - 16, booking.facility.name if booking.facility else "Facility")

    c.setFont("Helvetica", 8.5)
    c.setFillColor(colors.HexColor('#475569'))
    c.drawString(320, info_top - 30, f"Event Name: {booking.event_name}")
    event_date_str = booking.booking_date.strftime('%d %B %Y (%A)') if booking.booking_date else 'N/A'
    c.drawString(320, info_top - 43, f"Event Date: {event_date_str}")
    timing_str = f"{booking.slot_type or 'Slot'} ({booking.start_time.strftime('%I:%M %p')} - {booking.end_time.strftime('%I:%M %p')})" if (booking.start_time and booking.end_time) else "Configured Slot"
    c.drawString(320, info_top - 56, f"Timing: {timing_str}")
    c.drawString(320, info_top - 69, f"Expected Guests: {booking.guests_count} Person(s)")

    # 4. ITEMIZED PAYMENT BREAKDOWN TABLE
    table_top = info_top - 88
    
    # Draw Table Header
    c.setFillColor(colors.HexColor('#0f172a'))
    c.rect(40, table_top - 20, width - 80, 20, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 8.5)
    c.drawString(50, table_top - 14, "S.No.")
    c.drawString(85, table_top - 14, "Particulars / Charges Description")
    c.drawString(350, table_top - 14, "Category / Type")
    c.drawRightString(width - 50, table_top - 14, "Amount (INR)")

    # Row 1: Base Facility Charge
    y_pos = table_top - 38
    c.setFillColor(colors.HexColor('#f8fafc'))
    c.rect(40, y_pos - 4, width - 80, 22, fill=1, stroke=0)
    c.setFillColor(colors.HexColor('#0f172a'))
    c.setFont("Helvetica", 8.5)
    c.drawString(50, y_pos, "1.")
    c.drawString(85, y_pos, f"Facility Hire Charge - {booking.facility.name} ({booking.slot_type or 'Slot'})")
    c.drawString(350, y_pos, "Base Rental")
    c.drawRightString(width - 50, y_pos, f"Rs. {applied_charge:,.2f}")

    # Row 2: Security Deposit
    y_pos -= 22
    c.setFillColor(colors.white)
    c.rect(40, y_pos - 4, width - 80, 22, fill=1, stroke=0)
    c.setFillColor(colors.HexColor('#0f172a'))
    c.drawString(50, y_pos, "2.")
    c.drawString(85, y_pos, "Refundable Security Deposit (Post-event Inspection)")
    c.drawString(350, y_pos, "Deposit")
    c.drawRightString(width - 50, y_pos, f"Rs. {deposit:,.2f}")

    # Row 3: Statutory Tax
    y_pos -= 22
    c.setFillColor(colors.HexColor('#f8fafc'))
    c.rect(40, y_pos - 4, width - 80, 22, fill=1, stroke=0)
    c.setFillColor(colors.HexColor('#0f172a'))
    c.drawString(50, y_pos, "3.")
    c.drawString(85, y_pos, "Taxes & Statutory Levies")
    c.drawString(350, y_pos, "Exempt")
    c.drawRightString(width - 50, y_pos, "Rs. 0.00")

    # Table Border
    c.setStrokeColor(colors.HexColor('#cbd5e1'))
    c.setLineWidth(0.8)
    c.rect(40, y_pos - 4, width - 80, table_top - (y_pos - 4), fill=0, stroke=1)

    # Total Amount Row
    total_top = y_pos - 32
    c.setFillColor(colors.HexColor('#1e3a8a')) # Royal Blue
    c.roundRect(40, total_top - 4, width - 80, 24, 3, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 10)
    c.drawString(50, total_top + 3, "TOTAL AMOUNT RECEIVED IN FULL")
    c.drawRightString(width - 50, total_top + 3, f"INR Rs. {total_amount:,.2f}")

    # 5. AMOUNT IN WORDS & TERMS
    words_top = total_top - 20
    c.setFillColor(colors.HexColor('#0f172a'))
    c.setFont("Helvetica-Bold", 8.5)
    c.drawString(40, words_top, "Amount Received (in words):")
    c.setFont("Helvetica-Oblique", 8.5)
    c.drawString(175, words_top, number_to_words(total_amount))

    # Terms Section
    terms_top = words_top - 25
    c.setFillColor(colors.HexColor('#334155'))
    c.setFont("Helvetica-Bold", 8.5)
    c.drawString(40, terms_top, "TERMS & CONDITIONS:")
    c.setFont("Helvetica", 7.5)
    c.setFillColor(colors.HexColor('#64748b'))
    c.drawString(40, terms_top - 12, "1. The security deposit is refundable post-event subject to facility damage inspection by RWA management.")
    c.drawString(40, terms_top - 22, "2. Resident must ensure compliance with RWA noise and event guidelines during the booked hours.")
    c.drawString(40, terms_top - 32, f"3. This is an official computer-generated receipt issued on behalf of {rwa_name}.")

    # 6. AUTHORIZED SIGNATURE & DIGITAL STAMP BOX
    seal_top = terms_top - 60
    c.setStrokeColor(colors.HexColor('#94a3b8'))
    c.setLineWidth(0.8)
    c.roundRect(width - 230, seal_top - 45, 190, 55, 4, fill=0, stroke=1)

    c.setFillColor(colors.HexColor('#1e3a8a'))
    c.setFont("Helvetica-Bold", 8)
    c.drawCentredString(width - 135, seal_top - 10, f"FOR {rwa_name.upper()}")

    c.setFont("Helvetica", 7)
    c.setFillColor(colors.HexColor('#475569'))
    c.drawCentredString(width - 135, seal_top - 25, "[ Digitally Verified & Issued ]")
    c.drawCentredString(width - 135, seal_top - 37, "AUTHORIZED RWA SIGNATORY")

    # Bottom Copyright Footer
    c.setFillColor(colors.HexColor('#94a3b8'))
    c.setFont("Helvetica", 7)
    c.drawCentredString(width / 2.0, 20, f"ClusterFMS Society Management Engine  •  Official Receipt REC-2026-{booking.id:05d}  •  Page 1 of 1")

    c.save()
    buffer.seek(0)
    
    return send_file(
        buffer,
        as_attachment=True,
        download_name=f"Official_Booking_Receipt_REC{booking.id:04d}.pdf",
        mimetype='application/pdf'
    )


@bookings_bp.route('/api/facilities', methods=['GET'])
@csrf.exempt
@login_required
def api_list_facilities():
    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)
    query = Facility.query.filter_by(status='Active', is_bookable=True)
    if tenant_id:
        query = query.filter_by(tenant_id=tenant_id)
    facilities = query.all()
    
    fac_list = []
    for f in facilities:
        fac_list.append({
            'id': f.id,
            'name': f.name,
            'capacity': f.capacity,
            'description': f.description,
            'opening_hour': f.opening_hour.strftime('%H:%M') if f.opening_hour else '00:00',
            'closing_hour': f.closing_hour.strftime('%H:%M') if f.closing_hour else '23:59',
            'first_half_charge': float(f.first_half_charge) if f.first_half_charge else 0.0,
            'second_half_charge': float(f.second_half_charge) if f.second_half_charge else 0.0,
            'full_day_charge': float(f.full_day_charge) if f.full_day_charge else 0.0,
            'booking_charges': float(f.booking_charges) if f.booking_charges else 0.0,
            'deposit': float(f.deposit) if f.deposit else 0.0,
            'photo_url': f.photo_url
        })
    return jsonify({'success': True, 'facilities': fac_list})


@bookings_bp.route('/api/list', methods=['GET'])
@csrf.exempt
@login_required
def api_list_bookings():
    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)
    if current_user.role == 'users' and not current_user.resident:
        return jsonify({'success': False, 'message': 'No resident profile linked', 'bookings': []})
    
    query = Booking.query.options(
        joinedload(Booking.facility)
    )
    if current_user.role == 'users':
        query = query.filter_by(resident_id=current_user.resident.id)
    if tenant_id:
        query = query.filter_by(tenant_id=tenant_id)
        
    bookings = query.order_by(Booking.booking_date.desc()).all()
    booking_list = []
    for b in bookings:
        booking_list.append({
            'id': b.id,
            'facility_name': b.facility.name if b.facility else 'N/A',
            'booking_date': b.booking_date.isoformat() if b.booking_date else None,
            'start_time': b.start_time.strftime('%H:%M') if b.start_time else None,
            'end_time': b.end_time.strftime('%H:%M') if b.end_time else None,
            'status': b.status,
            'event_name': b.event_name or 'N/A',
            'guests_count': b.guests_count or 0,
            'charges': float(b.applied_charge) if b.applied_charge else 0.0,
            'remarks': b.remarks or ''
        })
    return jsonify({'success': True, 'bookings': booking_list})


@bookings_bp.route('/api/create', methods=['POST'])
@csrf.exempt
@login_required
def api_create_booking():
    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)
    if current_user.role == 'users' and not current_user.resident:
        return jsonify({'success': False, 'message': 'No resident profile linked'}), 400
        
    data = request.get_json() or {}
    facility_id = data.get('facility_id')
    booking_date_str = data.get('booking_date')
    slot_type = data.get('slot_type')
    event_name = data.get('event_name', '')
    guests_count = data.get('guests_count', 0)
    remarks = data.get('remarks', '')
    
    if not facility_id or not booking_date_str or not slot_type:
        return jsonify({'success': False, 'message': 'facility_id, booking_date, and slot_type are required.'}), 400
        
    try:
        booking_date = datetime.strptime(booking_date_str, '%Y-%m-%d').date()
    except ValueError:
        return jsonify({'success': False, 'message': 'Invalid date format, use YYYY-MM-DD.'}), 400
        
    if current_user.role not in ('SUPER ADMIN', 'admin') and booking_date < date.today():
        return jsonify({'success': False, 'message': 'Booking for past dates is not allowed.'}), 400
        
    facility = db.session.get(Facility, facility_id)
    if not facility or facility.status != 'Active' or not facility.is_bookable:
        return jsonify({'success': False, 'message': 'Selected facility is not available for booking.'}), 400
        
    if slot_type == 'First Half':
        start_time = facility.first_half_start
        end_time = facility.first_half_end
        applied_charge = facility.first_half_charge
    elif slot_type == 'Second Half':
        start_time = facility.second_half_start
        end_time = facility.second_half_end
        applied_charge = facility.second_half_charge
    elif slot_type == 'Full Day':
        start_time = facility.full_day_start
        end_time = facility.full_day_end
        applied_charge = facility.full_day_charge
    else:
        return jsonify({'success': False, 'message': 'Invalid slot type.'}), 400
        
    # Check availability overlap
    overlap = Booking.query.filter_by(facility_id=facility.id, booking_date=booking_date).filter(
        Booking.status.in_(['Approved', 'Pending']),
        Booking.start_time < end_time,
        Booking.end_time > start_time
    ).first()
    
    if overlap:
        return jsonify({'success': False, 'message': 'This facility is already booked/pending for the selected slot.'}), 400
        
    resident = current_user.resident
    booking = Booking(
        tenant_id=tenant_id,
        resident_id=resident.id,
        cluster_id=resident.cluster_id,
        tower_id=resident.tower_id,
        flat_id=resident.flat_id,
        facility_id=facility.id,
        booking_date=booking_date,
        slot_type=slot_type,
        start_time=start_time,
        end_time=end_time,
        applied_charge=applied_charge,
        event_name=event_name,
        guests_count=guests_count,
        remarks=remarks,
        status='Pending'
    )
    db.session.add(booking)
    db.session.commit()
    
    return jsonify({'success': True, 'message': 'Booking request submitted successfully.', 'booking_id': booking.id})


@bookings_bp.route('/api/cancel/<int:id>', methods=['POST'])
@csrf.exempt
@login_required
def api_cancel_booking(id):
    curr_res = current_user.resident
    booking = Booking.query.get_or_404(id)
    
    if current_user.role not in ['SUPER ADMIN', 'admin'] and (not curr_res or booking.resident_id != curr_res.id):
        return jsonify({'success': False, 'message': 'Unauthorized to cancel this booking.'}), 403
        
    if booking.status == 'Cancelled':
        return jsonify({'success': False, 'message': 'Booking is already cancelled.'}), 400
        
    booking.status = 'Cancelled'
    db.session.commit()
    return jsonify({'success': True, 'message': 'Booking cancelled successfully.'})
