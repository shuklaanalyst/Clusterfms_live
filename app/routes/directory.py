from flask import Blueprint, render_template, redirect, url_for, flash, request, abort, jsonify, session
from flask_login import login_required, current_user
from app.models import db, Cluster, Tower, Flat, Resident, ContactRequest, Notification, User
from app import csrf
from sqlalchemy.orm import joinedload
from datetime import datetime, UTC

directory_bp = Blueprint('directory', __name__)

@directory_bp.route('/')
@login_required
def resident_directory():
    cluster_id = request.args.get('cluster_id', type=int)
    tower_id = request.args.get('tower_id', type=int)
    flat_id = request.args.get('flat_id', type=int)
    
    query = Resident.query.options(
        joinedload(Resident.cluster),
        joinedload(Resident.tower),
        joinedload(Resident.flat)
    ).filter_by(is_active=True, status='Active')
    
    if cluster_id:
        query = query.filter_by(cluster_id=cluster_id)
    if tower_id:
        query = query.filter_by(tower_id=tower_id)
    if flat_id:
        query = query.filter_by(flat_id=flat_id)
        
    residents = query.order_by(Resident.name).all()
    
    curr_res = current_user.resident
    contact_states = {}
    approved_details = {}
    remaining_requests = 3
    
    if curr_res:
        # Calculate daily request limits
        today_start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0).replace(tzinfo=None)
        requests_today = ContactRequest.query.filter(
            ContactRequest.requester_id == curr_res.id,
            ContactRequest.created_at >= today_start,
            ContactRequest.is_active == True
        ).count()
        remaining_requests = max(0, 3 - requests_today)
        
        reqs = ContactRequest.query.filter_by(requester_id=curr_res.id, is_active=True).all()
        for r in reqs:
            contact_states[r.requested_id] = r.status
            if r.status == 'Approved':
                req_res = db.session.get(Resident, r.requested_id)
                if req_res:
                    approved_details[r.requested_id] = {
                        'mobile': req_res.mobile,
                        'email': req_res.email,
                        'emergency_contact': req_res.emergency_contact
                    }
                    
    clusters = Cluster.query.filter_by(status='Active', is_active=True).order_by(Cluster.name).all()
    
    return render_template(
        'directory/resident_directory.html',
        residents=residents,
        clusters=clusters,
        contact_states=contact_states,
        approved_details=approved_details,
        curr_res=curr_res,
        selected_cluster=cluster_id,
        selected_tower=tower_id,
        selected_flat=flat_id,
        remaining_requests=remaining_requests
    )

@directory_bp.route('/api/residents')
@login_required
def api_resident_directory():
    cluster_id = request.args.get('cluster_id', type=int)
    tower_id = request.args.get('tower_id', type=int)
    flat_id = request.args.get('flat_id', type=int)
    
    query = Resident.query.options(
        joinedload(Resident.cluster),
        joinedload(Resident.tower),
        joinedload(Resident.flat)
    ).filter_by(is_active=True, status='Active')
    
    if cluster_id:
        query = query.filter_by(cluster_id=cluster_id)
    if tower_id:
        query = query.filter_by(tower_id=tower_id)
    if flat_id:
        query = query.filter_by(flat_id=flat_id)
        
    residents = query.order_by(Resident.name).all()
    
    curr_res = current_user.resident
    contact_states = {}
    approved_details = {}
    remaining_requests = 3
    
    if curr_res:
        today_start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0).replace(tzinfo=None)
        requests_today = ContactRequest.query.filter(
            ContactRequest.requester_id == curr_res.id,
            ContactRequest.created_at >= today_start,
            ContactRequest.is_active == True
        ).count()
        remaining_requests = max(0, 3 - requests_today)
        
        reqs = ContactRequest.query.filter_by(requester_id=curr_res.id, is_active=True).all()
        for r in reqs:
            contact_states[r.requested_id] = r.status
            if r.status == 'Approved':
                req_res = db.session.get(Resident, r.requested_id)
                if req_res:
                    approved_details[r.requested_id] = {
                        'mobile': req_res.mobile,
                        'email': req_res.email,
                        'emergency_contact': req_res.emergency_contact
                    }
                    
    res_list = []
    for r in residents:
        r_dict = {
            'id': r.id,
            'name': r.name,
            'cluster_name': r.cluster.name if r.cluster else '',
            'tower_name': r.tower.name if r.tower else '',
            'flat_number': r.flat.flat_number if r.flat else '',
            'type': r.type,
            'profile_picture': r.user.profile_picture if r.user else None,
            'contact_status': contact_states.get(r.id, None)
        }
        if r.id == (curr_res.id if curr_res else -1):
            r_dict['is_self'] = True
            r_dict['mobile'] = r.mobile
            r_dict['email'] = r.email
        elif contact_states.get(r.id) == 'Approved':
            r_dict['mobile'] = approved_details[r.id]['mobile']
            r_dict['email'] = approved_details[r.id]['email']
            r_dict['emergency_contact'] = approved_details[r.id]['emergency_contact']
        res_list.append(r_dict)

    return jsonify({'success': True, 'remaining_requests': remaining_requests, 'residents': res_list})

@directory_bp.route('/request-contact/<int:resident_id>', methods=['POST'])
@csrf.exempt
@login_required
def request_contact(resident_id):
    curr_res = current_user.resident
    if not curr_res:
        return jsonify({'success': False, 'message': 'Only registered residents can request contact details.'}), 403
        
    target_res = Resident.query.get_or_404(resident_id)
    if target_res.id == curr_res.id:
        return jsonify({'success': False, 'message': 'You cannot request your own contact details.'}), 400
        
    # Enforce request limit of 3 per day
    today_start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0).replace(tzinfo=None)
    requests_today = ContactRequest.query.filter(
        ContactRequest.requester_id == curr_res.id,
        ContactRequest.created_at >= today_start,
        ContactRequest.is_active == True
    ).count()
    if requests_today >= 3:
        return jsonify({'success': False, 'message': 'You have reached your daily limit of 3 contact requests.'}), 400
        
    existing = ContactRequest.query.filter_by(
        requester_id=curr_res.id,
        requested_id=target_res.id,
        is_active=True
    ).first()
    
    if existing:
        return jsonify({'success': False, 'message': f'A contact request is already {existing.status.lower()}.'}), 400
        
    req = ContactRequest(
        requester_id=curr_res.id,
        requested_id=target_res.id,
        status='Pending',
        created_by=current_user.id
    )
    db.session.add(req)
    db.session.flush()
    
    if target_res.user_id:
        notif = Notification(
            user_id=target_res.user_id,
            title="New Contact Details Request",
            message=f"{curr_res.name} has requested your contact details. Review this under Directory -> Approvals.",
            link=url_for('directory.approvals'),
            created_by=current_user.id
        )
        db.session.add(notif)
        
    db.session.commit()
    
    # Send email to target resident notifying them of the request
    if target_res.email:
        try:
            from app.utils.email import send_system_email
            email_subject = f"New Contact Details Request - {curr_res.name}"
            email_body = f"""
            <html>
            <head>
                <style>
                    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; line-height: 1.6; color: #374151; }}
                    .container {{ max-width: 600px; margin: 0 auto; padding: 20px; border: 1px solid #e5e7eb; border-radius: 12px; background-color: #ffffff; }}
                    h2 {{ color: #0284c7; border-bottom: 2px solid #0284c7; padding-bottom: 8px; font-size: 20px; }}
                    .btn {{ display: inline-block; padding: 10px 20px; background-color: #0284c7; color: #ffffff; text-decoration: none; border-radius: 8px; font-weight: 600; margin-top: 15px; }}
                    .footer {{ margin-top: 25px; font-size: 0.8rem; color: #9ca3af; border-top: 1px solid #e5e7eb; padding-top: 10px; text-align: center; }}
                </style>
            </head>
            <body>
                <div class="container">
                    <h2>New Contact Details Request</h2>
                    <p>Hello <strong>{target_res.name}</strong>,</p>
                    <p>Your fellow resident <strong>{curr_res.name}</strong> has requested to view your contact details.</p>
                    <p>You can review and approve or decline this request from the Resident Directory Approvals page.</p>
                    <a href="{url_for('directory.approvals', _external=True)}" class="btn">Review Request</a>
                    <div class="footer">
                        <p>This is an automated system email from Cluster Facilities Management Software.</p>
                    </div>
                </div>
            </body>
            </html>
            """
            send_system_email(target_res.email, email_subject, email_body)
        except Exception as e:
            print(f"[Contact Request Email Error]: {e}")
    
    from app.routes.auth import log_activity
    log_activity('Request Contact Details', f"From Resident {curr_res.id} to Resident {target_res.id}")
    
    return jsonify({'success': True, 'message': 'Contact request sent successfully.'})

@directory_bp.route('/approvals')
@login_required
def approvals():
    curr_res = current_user.resident
    
    if current_user.role in ['SUPER ADMIN', 'admin']:
        incoming_requests = ContactRequest.query.options(
            joinedload(ContactRequest.requester),
            joinedload(ContactRequest.requested)
        ).filter_by(is_active=True).order_by(ContactRequest.created_at.desc()).all()
        outgoing_requests = []
    else:
        if not curr_res:
            flash('Only registered residents have an approvals profile.', 'info')
            return redirect(url_for('main.dashboard'))
            
        incoming_requests = ContactRequest.query.options(
            joinedload(ContactRequest.requester)
        ).filter_by(requested_id=curr_res.id, is_active=True).order_by(ContactRequest.created_at.desc()).all()
        
        outgoing_requests = ContactRequest.query.options(
            joinedload(ContactRequest.requested)
        ).filter_by(requester_id=curr_res.id, is_active=True).order_by(ContactRequest.created_at.desc()).all()
        
    return render_template(
        'directory/approvals.html',
        incoming_requests=incoming_requests,
        outgoing_requests=outgoing_requests,
        curr_res=curr_res
    )

@directory_bp.route('/approve-request/<int:request_id>', methods=['POST'])
@login_required
def approve_request(request_id):
    curr_res = current_user.resident
    req = ContactRequest.query.get_or_404(request_id)
    
    if current_user.role not in ['SUPER ADMIN', 'admin'] and (not curr_res or req.requested_id != curr_res.id):
        abort(403)
        
    if req.status != 'Pending':
        flash('This request has already been processed.', 'warning')
        return redirect(url_for('directory.approvals'))
        
    req.status = 'Approved'
    req.updated_by = current_user.id
    
    requester_resident = db.session.get(Resident, req.requester_id)
    if requester_resident and requester_resident.user_id:
        notif = Notification(
            user_id=requester_resident.user_id,
            title="Contact Request Approved",
            message=f"{req.requested.name} approved your contact details request. Details have been sent to your email.",
            link=url_for('directory.resident_directory'),
            created_by=current_user.id
        )
        db.session.add(notif)
        
    db.session.commit()
    
    if requester_resident and requester_resident.email:
        subject = f"Contact Details Approved - {req.requested.name}"
        html_body = f"""
        <html>
        <head>
            <style>
                body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; line-height: 1.6; color: #374151; }}
                .container {{ max-width: 600px; margin: 0 auto; padding: 20px; border: 1px solid #e5e7eb; border-radius: 12px; background-color: #ffffff; }}
                h2 {{ color: #0284c7; border-bottom: 2px solid #0284c7; padding-bottom: 8px; font-size: 20px; }}
                table {{ border-collapse: collapse; width: 100%; margin-top: 15px; }}
                th, td {{ border: 1px solid #e5e7eb; padding: 12px; text-align: left; }}
                th {{ background-color: #f9fafb; font-weight: 600; width: 35%; color: #4b5563; }}
                td {{ color: #1f2937; }}
                .footer {{ margin-top: 25px; font-size: 0.8rem; color: #9ca3af; border-top: 1px solid #e5e7eb; padding-top: 10px; text-align: center; }}
            </style>
        </head>
        <body>
            <div class="container">
                <h2>Contact Details Request Approved</h2>
                <p>Hello <strong>{requester_resident.name}</strong>,</p>
                <p>Your request to view the contact details for <strong>{req.requested.name}</strong> has been approved. The requested resident's details are provided below:</p>
                
                <table>
                    <tr><th>Resident Name</th><td>{req.requested.name}</td></tr>
                    <tr><th>Cluster Name</th><td>{req.requested.cluster.name}</td></tr>
                    <tr><th>Tower Number</th><td>{req.requested.tower.name}</td></tr>
                    <tr><th>Flat Number</th><td>{req.requested.flat.flat_number}</td></tr>
                    <tr><th>Residing Status</th><td>{req.requested.flat.status}</td></tr>
                    <tr><th>Resident Type</th><td>{req.requested.type}</td></tr>
                    <tr><th>Mobile Number</th><td><strong>{req.requested.mobile}</strong></td></tr>
                    <tr><th>Email Address</th><td><a href="mailto:{req.requested.email}">{req.requested.email}</a></td></tr>
                    <tr><th>Emergency Contact</th><td>{req.requested.emergency_contact or 'N/A'}</td></tr>
                </table>
                
                <p style="margin-top: 20px;">You can also view these details directly in the <a href="{url_for('directory.resident_directory', _external=True)}">Resident Directory</a>.</p>
                
                <div class="footer">
                    <p>This is an automated system email from Cluster Facilities Management Software.</p>
                </div>
            </div>
        </body>
        </html>
        """
        try:
            from app.utils.email import send_system_email
            send_system_email(requester_resident.email, subject, html_body)
        except Exception as e:
            print(f"[Contact Request Email Error]: {e}")
            
    from app.routes.auth import log_activity
    log_activity('Approve Contact Request', f"Request ID: {req.id}, Approved by: {current_user.username}")
    
    flash(f"You have approved the contact request from {req.requester.name}.", "success")
    return redirect(url_for('directory.approvals'))

@directory_bp.route('/reject-request/<int:request_id>', methods=['POST'])
@login_required
def reject_request(request_id):
    curr_res = current_user.resident
    req = ContactRequest.query.get_or_404(request_id)
    
    if current_user.role not in ['SUPER ADMIN', 'admin'] and (not curr_res or req.requested_id != curr_res.id):
        abort(403)
        
    if req.status != 'Pending':
        flash('This request has already been processed.', 'warning')
        return redirect(url_for('directory.approvals'))
        
    req.status = 'Rejected'
    req.updated_by = current_user.id
    
    requester_resident = db.session.get(Resident, req.requester_id)
    if requester_resident and requester_resident.user_id:
        notif = Notification(
            user_id=requester_resident.user_id,
            title="Contact Request Declined",
            message=f"{req.requested.name} declined your contact details request.",
            link=url_for('directory.resident_directory'),
            created_by=current_user.id
        )
        db.session.add(notif)
        
    db.session.commit()
    
    from app.routes.auth import log_activity
    log_activity('Reject Contact Request', f"Request ID: {req.id}, Rejected by: {current_user.username}")
    
    flash(f"You have declined the contact request from {req.requester.name}.", "info")
    return redirect(url_for('directory.approvals'))

@directory_bp.route('/api/notifications/recent', methods=['GET'])
@login_required
def get_recent_notifications():
    unread_count = Notification.query.filter_by(user_id=current_user.id, is_read=False).filter(Notification.deleted_at == None).count()
    notifs = Notification.query.filter_by(user_id=current_user.id).filter(Notification.deleted_at == None)\
        .order_by(Notification.created_at.desc()).limit(5).all()
        
    notif_list = []
    for n in notifs:
        if n.created_at:
            time_diff = datetime.now(UTC).replace(tzinfo=None) - n.created_at
            if time_diff.days > 0:
                time_str = f"{time_diff.days}d ago"
            elif time_diff.seconds >= 3600:
                time_str = f"{time_diff.seconds // 3600}h ago"
            elif time_diff.seconds >= 60:
                time_str = f"{time_diff.seconds // 60}m ago"
            else:
                time_str = "Just now"
        else:
            time_str = "Just now"
            
        notif_list.append({
            'id': n.id,
            'title': n.title,
            'message': n.message,
            'link': n.link,
            'is_read': n.is_read,
            'created_at': time_str
        })
        
    return jsonify({
        'unread_count': unread_count,
        'notifications': notif_list
    })

@directory_bp.route('/api/notifications/mark-all-read', methods=['POST'])
@csrf.exempt
@login_required
def mark_all_notifications_read():
    Notification.query.filter_by(user_id=current_user.id, is_read=False).update(
        {Notification.is_read: True}, synchronize_session=False
    )
    db.session.commit()
    return jsonify({'success': True})

@directory_bp.route('/api/notifications/<int:id>/read', methods=['POST'])
@csrf.exempt
@login_required
def mark_notification_read(id):
    notif = Notification.query.filter_by(id=id, user_id=current_user.id).first_or_404()
    notif.is_read = True
    db.session.commit()
    return jsonify({'success': True})

@directory_bp.route('/api/profile', methods=['GET'])
@csrf.exempt
@login_required
def api_get_profile():
    curr_res = current_user.resident
    if not curr_res:
        return jsonify({
            'success': False, 
            'message': 'No resident profile linked to your user account.'
        }), 404
        
    tenant = current_user.tenant
    rwa_name = (tenant.society_name or tenant.name) if tenant else ''

    # Get associated owner names
    owner_names = []
    if curr_res.owner_name_1:
        owner_names.append(curr_res.owner_name_1)
    if curr_res.owner_name_2:
        owner_names.append(curr_res.owner_name_2)
    if curr_res.owner_name_3:
        owner_names.append(curr_res.owner_name_3)
        
    return jsonify({
        'success': True,
        'profile': {
            'id': curr_res.id,
            'name': curr_res.name,
            'email': curr_res.email,
            'mobile': curr_res.mobile,
            'type': curr_res.type,
            'flat_number': curr_res.flat.flat_number if curr_res.flat else '',
            'tower_name': curr_res.tower.name if curr_res.tower else '',
            'cluster_name': curr_res.cluster.name if curr_res.cluster else '',
            'rwa_name': rwa_name,
            'status': curr_res.status,
            'emergency_contact': curr_res.emergency_contact or '',
            'pet': curr_res.pet or 'None',
            'possession_date': curr_res.possession_date or '',
            'agreement_start_date': curr_res.agreement_start_date or '',
            'agreement_end_date': curr_res.agreement_end_date or '',
            'owner_names': owner_names,
            'vehicles': curr_res.get_vehicle_details_list(),
            'family_members': curr_res.get_family_members_list()
        }
    })
