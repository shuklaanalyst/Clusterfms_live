import os
import json
import secrets
import threading
from datetime import datetime, UTC, date, time, timedelta
from functools import wraps
from flask import Blueprint, render_template, redirect, url_for, flash, request, abort, jsonify, current_app, g
from flask_login import login_required, current_user
from sqlalchemy import func, or_, and_, desc
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from app.models import db, User, Tenant, AuditLog, Survey, SurveyField, SurveyFieldOption, SurveyResponse, SurveyResponseDetail
from app.routes.auth import log_activity
from app.routes.excel import style_header_row, style_data_row, auto_col_width, make_workbook_response
from app import csrf

survey_bp = Blueprint('survey', __name__)

@survey_bp.app_template_filter('from_json_string_safe')
def from_json_string_safe(value):
    if not value:
        return None
    try:
        return json.loads(value)
    except Exception:
        return None

@survey_bp.app_template_filter('from_json_or_string')
def from_json_or_string(value):
    if not value:
        return ""
    try:
        return json.loads(value)
    except Exception:
        return value

def roles_required(*roles):
    """RBAC decorator allowing specific roles and system-wide Developers."""
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if not current_user.is_authenticated:
                abort(403)
            # System-wide developers bypass tenant-level role checks
            if current_user.role in ('Developer', 'Sub-Developer'):
                return f(*args, **kwargs)
            if current_user.role not in roles:
                abort(403)
            return f(*args, **kwargs)
        return decorated_function
    return decorator

def parse_user_agent(ua_string):
    """Extract browser and device information from user agent string."""
    if not ua_string:
        return "Unknown", "Unknown", "Unknown"
    ua_lower = ua_string.lower()
    
    # Device detection
    if "mobi" in ua_lower or "android" in ua_lower or "iphone" in ua_lower:
        device = "Mobile"
    elif "tablet" in ua_lower or "ipad" in ua_lower:
        device = "Tablet"
    else:
        device = "Desktop"
        
    # Browser detection
    if "chrome" in ua_lower or "crios" in ua_lower:
        browser = "Chrome"
    elif "safari" in ua_lower and "chrome" not in ua_lower and "chromium" not in ua_lower:
        browser = "Safari"
    elif "firefox" in ua_lower or "fxios" in ua_lower:
        browser = "Firefox"
    elif "edge" in ua_lower or "edg" in ua_lower:
        browser = "Edge"
    elif "msie" in ua_lower or "trident" in ua_lower:
        browser = "Internet Explorer"
    else:
        browser = "Other"
        
    return browser, device, ua_string

def get_current_date():
    return datetime.now(UTC).replace(tzinfo=None)

# ══════════════════════════════════════════════════════════════════════════════
# SURVEY DASHBOARD & LIST
# ══════════════════════════════════════════════════════════════════════════════

@survey_bp.route('/dashboard')
@login_required
@roles_required('SUPER ADMIN', 'admin')
def dashboard():
    now = get_current_date()
    
    total_surveys = Survey.query.filter_by(is_active=True).count()
    
    active_surveys = Survey.query.filter_by(is_active=True, status='Active').filter(
        (Survey.start_date == None) | (Survey.start_date <= now)
    ).filter(
        (Survey.end_date == None) | (Survey.end_date >= now)
    ).count()
    
    total_responses = SurveyResponse.query.filter_by(is_active=True).count()
    
    today_start = datetime.combine(date.today(), time.min)
    today_responses = SurveyResponse.query.filter_by(is_active=True).filter(
        SurveyResponse.submission_date >= today_start
    ).count()

    return render_template(
        'survey/dashboard.html',
        total_surveys=total_surveys,
        active_surveys=active_surveys,
        total_responses=total_responses,
        today_responses=today_responses
    )

@survey_bp.route('/dashboard/chart-data')
@login_required
@roles_required('SUPER ADMIN', 'admin')
def dashboard_chart_data():
    # 1. Submissions Trend (Last 7 Days)
    today = date.today()
    dates_list = [today - timedelta(days=i) for i in range(6, -1, -1)]
    labels = [d.strftime('%Y-%m-%d') for d in dates_list]
    
    trend_data = []
    for d in dates_list:
        d_start = datetime.combine(d, time.min)
        d_end = datetime.combine(d, time.max)
        cnt = SurveyResponse.query.filter_by(is_active=True).filter(
            SurveyResponse.submission_date >= d_start,
            SurveyResponse.submission_date <= d_end
        ).count()
        trend_data.append(cnt)

    # 2. Response Count per Survey
    surveys = Survey.query.filter_by(is_active=True).all()
    survey_labels = [s.name[:20] for s in surveys]
    survey_counts = []
    for s in surveys:
        cnt = SurveyResponse.query.filter_by(survey_id=s.id, is_active=True).count()
        survey_counts.append(cnt)

    return jsonify({
        'trend': {
            'labels': labels,
            'data': trend_data
        },
        'distribution': {
            'labels': survey_labels,
            'data': survey_counts
        }
    })

@survey_bp.route('/')
@login_required
@roles_required('SUPER ADMIN', 'admin')
def list_surveys():
    return render_template('survey/list.html')

@survey_bp.route('/api/data')
@login_required
@roles_required('SUPER ADMIN', 'admin')
def surveys_data():
    draw = request.args.get('draw', 1, type=int)
    start = request.args.get('start', 0, type=int)
    length = request.args.get('length', 10, type=int)
    search_value = request.args.get('search[value]', '').strip()

    query = Survey.query.filter_by(is_active=True)
    total_records = query.count()

    if search_value:
        search_pattern = f"%{search_value}%"
        query = query.filter(
            or_(
                Survey.name.ilike(search_pattern),
                Survey.description.ilike(search_pattern)
            )
        )
    filtered_count = query.count()

    # Sorting
    order_col_idx = request.args.get('order[0][column]', 0, type=int)
    order_dir = request.args.get('order[0][dir]', 'desc')
    
    col_map = {
        0: Survey.id,
        1: Survey.name,
        2: Survey.start_date,
        3: Survey.end_date,
        4: Survey.status
    }
    
    sort_col = col_map.get(order_col_idx, Survey.id)
    if order_dir == 'asc':
        query = query.order_by(sort_col.asc())
    else:
        query = query.order_by(sort_col.desc())

    surveys = query.offset(start).limit(length).all()
    
    data = []
    now = get_current_date()
    for s in surveys:
        resp_count = SurveyResponse.query.filter_by(survey_id=s.id, is_active=True).count()
        
        # Check active status chronologically
        is_active_now = s.status == 'Active'
        if is_active_now:
            if s.start_date and s.start_date > now:
                is_active_now = False
            if s.end_date and s.end_date < now:
                is_active_now = False

        data.append({
            'id': s.id,
            'name': s.name,
            'start_date': s.start_date.strftime('%Y-%m-%d %H:%M') if s.start_date else 'N/A',
            'end_date': s.end_date.strftime('%Y-%m-%d %H:%M') if s.end_date else 'N/A',
            'status': s.status,
            'is_active_now': is_active_now,
            'is_anonymous': s.is_anonymous,
            'token': s.token,
            'responses_count': resp_count
        })

    return jsonify({
        'draw': draw,
        'recordsTotal': total_records,
        'recordsFiltered': filtered_count,
        'data': data
    })


# ══════════════════════════════════════════════════════════════════════════════
# SURVEY BUILDER (CREATE / EDIT / DELETE)
# ══════════════════════════════════════════════════════════════════════════════

@survey_bp.route('/create', methods=['GET', 'POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def create_survey():
    if request.method == 'GET':
        return render_template('survey/form_builder.html', survey_id=None, survey_json="null")
        
    try:
        payload = request.get_json()
        if not payload:
            return jsonify({'success': False, 'error': 'Invalid payload.'}), 400
            
        settings = payload.get('settings', {})
        fields = payload.get('fields', [])
        
        if not settings.get('name'):
            return jsonify({'success': False, 'error': 'Survey name is required.'}), 400
            
        # Parse dates
        start_date = None
        end_date = None
        if settings.get('start_date'):
            start_date = datetime.fromisoformat(settings['start_date'].replace('Z', ''))
        if settings.get('end_date'):
            end_date = datetime.fromisoformat(settings['end_date'].replace('Z', ''))

        # Create Survey
        survey = Survey(
            name=settings['name'],
            description=settings.get('description'),
            start_date=start_date,
            end_date=end_date,
            is_anonymous=settings.get('is_anonymous', False),
            allow_multiple_responses=settings.get('allow_multiple_responses', False),
            thank_you_message=settings.get('thank_you_message') or "Thank you for completing the survey.",
            status=settings.get('status', 'Active'),
            token=secrets.token_urlsafe(32)
        )
        db.session.add(survey)
        db.session.flush() # Populate survey.id

        # Create fields
        for idx, f in enumerate(fields):
            field = SurveyField(
                survey_id=survey.id,
                label=f['label'],
                field_type=f['field_type'],
                placeholder=f.get('placeholder'),
                is_required=f.get('is_required', False),
                default_value=f.get('default_value'),
                min_value=str(f.get('min_value')) if f.get('min_value') is not None else None,
                max_value=str(f.get('max_value')) if f.get('max_value') is not None else None,
                conditional_visibility=json.dumps(f.get('conditional_visibility')) if f.get('conditional_visibility') else None,
                display_order=idx
            )
            db.session.add(field)
            db.session.flush()
            
            # Save options if dropdown, multiselect, radio, checkbox
            if f['field_type'] in ('dropdown', 'multiselect', 'radio', 'checkbox') and f.get('options'):
                for opt_idx, opt in enumerate(f['options']):
                    option = SurveyFieldOption(
                        field_id=field.id,
                        option_value=opt,
                        display_order=opt_idx
                    )
                    db.session.add(option)

        db.session.commit()
        log_activity('Create Survey', f"Name: {survey.name}")
        return jsonify({'success': True, 'redirect': url_for('survey.list_surveys')})
        
    except Exception as e:
        db.session.rollback()
        current_app.logger.error(f"Error creating survey: {e}")
        return jsonify({'success': False, 'error': str(e)}), 500

@survey_bp.route('/edit/<int:id>', methods=['GET', 'POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def edit_survey(id):
    survey = Survey.query.filter_by(id=id, is_active=True).first_or_404()
    
    if request.method == 'GET':
        # Serialize survey details to prefill builder
        fields_data = []
        for f in survey.fields:
            if not f.is_active:
                continue
            opts = [o.option_value for o in f.options if o.is_active]
            cond = json.loads(f.conditional_visibility) if f.conditional_visibility else None
            
            fields_data.append({
                'id': f.id,
                'label': f.label,
                'field_type': f.field_type,
                'placeholder': f.placeholder,
                'is_required': f.is_required,
                'default_value': f.default_value,
                'min_value': f.min_value,
                'max_value': f.max_value,
                'conditional_visibility': cond,
                'options': opts,
                'display_order': f.display_order
            })
            
        survey_json = {
            'id': survey.id,
            'name': survey.name,
            'description': survey.description or "",
            'start_date': survey.start_date.isoformat() if survey.start_date else "",
            'end_date': survey.end_date.isoformat() if survey.end_date else "",
            'is_anonymous': survey.is_anonymous,
            'allow_multiple_responses': survey.allow_multiple_responses,
            'thank_you_message': survey.thank_you_message,
            'status': survey.status,
            'fields': fields_data
        }
        return render_template('survey/form_builder.html', survey_id=survey.id, survey_json=json.dumps(survey_json))
        
    try:
        payload = request.get_json()
        if not payload:
            return jsonify({'success': False, 'error': 'Invalid payload.'}), 400
            
        settings = payload.get('settings', {})
        fields = payload.get('fields', [])
        
        if not settings.get('name'):
            return jsonify({'success': False, 'error': 'Survey name is required.'}), 400
            
        # Parse dates
        start_date = None
        end_date = None
        if settings.get('start_date'):
            start_date = datetime.fromisoformat(settings['start_date'].replace('Z', ''))
        if settings.get('end_date'):
            end_date = datetime.fromisoformat(settings['end_date'].replace('Z', ''))

        # Update settings
        survey.name = settings['name']
        survey.description = settings.get('description')
        survey.start_date = start_date
        survey.end_date = end_date
        survey.is_anonymous = settings.get('is_anonymous', False)
        survey.allow_multiple_responses = settings.get('allow_multiple_responses', False)
        survey.thank_you_message = settings.get('thank_you_message') or "Thank you for completing the survey."
        survey.status = settings.get('status', 'Active')

        # Get existing active fields
        existing_fields = {f.id: f for f in survey.fields if f.is_active}
        incoming_field_ids = set()

        for idx, f in enumerate(fields):
            f_id = f.get('id')
            cond_str = json.dumps(f.get('conditional_visibility')) if f.get('conditional_visibility') else None
            
            if f_id and int(f_id) in existing_fields:
                # Update existing field
                field = existing_fields[int(f_id)]
                field.label = f['label']
                field.placeholder = f.get('placeholder')
                field.is_required = f.get('is_required', False)
                field.default_value = f.get('default_value')
                field.min_value = str(f.get('min_value')) if f.get('min_value') is not None else None
                field.max_value = str(f.get('max_value')) if f.get('max_value') is not None else None
                field.conditional_visibility = cond_str
                field.display_order = idx
                incoming_field_ids.add(field.id)
            else:
                # Create new field
                field = SurveyField(
                    survey_id=survey.id,
                    label=f['label'],
                    field_type=f['field_type'],
                    placeholder=f.get('placeholder'),
                    is_required=f.get('is_required', False),
                    default_value=f.get('default_value'),
                    min_value=str(f.get('min_value')) if f.get('min_value') is not None else None,
                    max_value=str(f.get('max_value')) if f.get('max_value') is not None else None,
                    conditional_visibility=cond_str,
                    display_order=idx
                )
                db.session.add(field)
                db.session.flush()

            # Always refresh/replace options for select fields to keep simple
            # Since options do not have foreign keys pointing to them from responses
            SurveyFieldOption.query.filter_by(field_id=field.id).delete()
            if f['field_type'] in ('dropdown', 'multiselect', 'radio', 'checkbox') and f.get('options'):
                for opt_idx, opt in enumerate(f['options']):
                    option = SurveyFieldOption(
                        field_id=field.id,
                        option_value=opt,
                        display_order=opt_idx
                    )
                    db.session.add(option)

        # Soft-delete removed fields
        for old_id, old_f in existing_fields.items():
            if old_id not in incoming_field_ids:
                old_f.is_active = False
                old_f.deleted_at = get_current_date()

        db.session.commit()
        log_activity('Update Survey', f"Name: {survey.name}")
        return jsonify({'success': True, 'redirect': url_for('survey.list_surveys')})
        
    except Exception as e:
        db.session.rollback()
        current_app.logger.error(f"Error updating survey: {e}")
        return jsonify({'success': False, 'error': str(e)}), 500

@survey_bp.route('/delete/<int:id>', methods=['POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def delete_survey(id):
    survey = Survey.query.filter_by(id=id, is_active=True).first_or_404()
    now = get_current_date()
    
    survey.is_active = False
    survey.deleted_at = now
    
    # Soft delete related fields
    for f in survey.fields:
        f.is_active = False
        f.deleted_at = now
        
    db.session.commit()
    log_activity('Delete Survey', f"Name: {survey.name}")
    flash(f"Survey '{survey.name}' deleted successfully.", "success")
    return redirect(url_for('survey.list_surveys'))


# ══════════════════════════════════════════════════════════════════════════════
# SURVEY REPORTING & RESPONSE MANAGEMENT
# ══════════════════════════════════════════════════════════════════════════════

@survey_bp.route('/responses/<int:survey_id>')
@login_required
@roles_required('SUPER ADMIN', 'admin')
def view_responses(survey_id):
    survey = Survey.query.filter_by(id=survey_id, is_active=True).first_or_404()
    active_fields = SurveyField.query.filter_by(survey_id=survey.id, is_active=True).order_by(SurveyField.display_order).all()
    return render_template('survey/view_responses.html', survey=survey, active_fields=active_fields)

@survey_bp.route('/responses/<int:survey_id>/data')
@login_required
@roles_required('SUPER ADMIN', 'admin')
def responses_data(survey_id):
    survey = Survey.query.filter_by(id=survey_id, is_active=True).first_or_404()
    active_fields = SurveyField.query.filter_by(survey_id=survey.id, is_active=True).order_by(SurveyField.display_order).all()

    draw = request.args.get('draw', 1, type=int)
    start = request.args.get('start', 0, type=int)
    length = request.args.get('length', 10, type=int)
    search_value = request.args.get('search[value]', '').strip()

    query = SurveyResponse.query.filter_by(survey_id=survey.id, is_active=True)
    total_records = query.count()

    # Search: checks submitted values
    if search_value:
        search_pattern = f"%{search_value}%"
        query = query.outerjoin(SurveyResponseDetail).filter(
            or_(
                SurveyResponse.ip_address.ilike(search_pattern),
                SurveyResponse.browser.ilike(search_pattern),
                SurveyResponse.device.ilike(search_pattern),
                SurveyResponseDetail.value.ilike(search_pattern)
            )
        ).distinct()

    filtered_count = query.count()

    # Sorting
    order_col_idx = request.args.get('order[0][column]', 0, type=int)
    order_dir = request.args.get('order[0][dir]', 'desc')

    if order_dir == 'asc':
        query = query.order_by(SurveyResponse.submission_date.asc())
    else:
        query = query.order_by(SurveyResponse.submission_date.desc())

    responses = query.offset(start).limit(length).all()

    data = []
    for r in responses:
        # Map values by field ID
        details_map = {d.field_id: d.value for d in r.details if d.is_active}
        
        row = {
            'id': r.id,
            'submission_date': r.submission_date.strftime('%Y-%m-%d %H:%M'),
            'ip_address': r.ip_address or 'Anonymous',
            'browser': r.browser or 'Unknown',
            'device': r.device or 'Unknown'
        }
        
        # Add dynamic fields to row data
        for f in active_fields:
            val = details_map.get(f.id, "")
            # Shorten values for table display if too long
            if val and len(val) > 40:
                if val.startswith('data:image/') or val.startswith('/static/uploads/'):
                    val = "🖼️ File/Signature"
                else:
                    val = val[:40] + "..."
            row[f"field_{f.id}"] = val or "-"
            
        data.append(row)

    return jsonify({
        'draw': draw,
        'recordsTotal': total_records,
        'recordsFiltered': filtered_count,
        'data': data
    })

@survey_bp.route('/responses/detail/<int:response_id>')
@login_required
@roles_required('SUPER ADMIN', 'admin')
def response_detail(response_id):
    resp = SurveyResponse.query.filter_by(id=response_id, is_active=True).first_or_404()
    survey = Survey.query.filter_by(id=resp.survey_id, is_active=True).first_or_404()
    
    # Load all active fields and map values
    active_fields = SurveyField.query.filter_by(survey_id=survey.id, is_active=True).order_by(SurveyField.display_order).all()
    details_map = {d.field_id: d.value for d in resp.details if d.is_active}
    
    answers = []
    for f in active_fields:
        val = details_map.get(f.id, "")
        parsed_val = val
        if f.field_type in ('checkbox', 'multiselect') and val:
            try:
                parsed_val = json.loads(val)
            except Exception:
                parsed_val = [val]
                
        answers.append({
            'label': f.label,
            'field_type': f.field_type,
            'value': parsed_val
        })

    # Group answers into rows of up to 3 fields (6-column table: label + value pairs)
    grouped_rows = []
    current_row = []
    
    for ans in answers:
        is_large = ans['field_type'] in ('textarea', 'signature', 'address', 'file')
        if is_large:
            if current_row:
                grouped_rows.append(current_row)
                current_row = []
            grouped_rows.append([ans])
        else:
            current_row.append(ans)
            if len(current_row) == 3:
                grouped_rows.append(current_row)
                current_row = []
                
    if current_row:
        grouped_rows.append(current_row)

    return render_template(
        'survey/response_detail.html',
        response=resp,
        survey=survey,
        answers=answers,
        grouped_rows=grouped_rows
    )

@survey_bp.route('/responses/delete/<int:response_id>', methods=['POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def delete_response(response_id):
    resp = SurveyResponse.query.filter_by(id=response_id, is_active=True).first_or_404()
    now = get_current_date()
    
    resp.is_active = False
    resp.deleted_at = now
    
    # Soft delete details
    for d in resp.details:
        d.is_active = False
        d.deleted_at = now
        
    db.session.commit()
    log_activity('Delete Survey Response', f"Response ID: {response_id} for Survey: {resp.survey_id}")
    return jsonify({'success': True, 'message': 'Response deleted successfully.'})

@survey_bp.route('/responses/export/<int:survey_id>')
@login_required
@roles_required('SUPER ADMIN', 'admin')
def export_responses_excel(survey_id):
    survey = Survey.query.filter_by(id=survey_id, is_active=True).first_or_404()
    active_fields = SurveyField.query.filter_by(survey_id=survey.id, is_active=True).order_by(SurveyField.display_order).all()
    responses = SurveyResponse.query.filter_by(survey_id=survey_id, is_active=True).order_by(SurveyResponse.submission_date.desc()).all()

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Responses"

    CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
    
    # Title Row
    cols_count = 5 + len(active_fields)
    title_letter = get_column_letter(cols_count)
    ws.merge_cells(f"A1:{title_letter}1")
    title_cell = ws["A1"]
    title_cell.value = f"Survey Responses: {survey.name}"
    title_cell.font  = Font(bold=True, size=12, color="1E3A5F")
    title_cell.alignment = CENTER
    ws.row_dimensions[1].height = 25

    # Headers
    headers = ["Response ID", "Submission Date", "IP Address", "Browser", "Device"] + [f.label for f in active_fields]
    for i, h in enumerate(headers, 1):
        ws.cell(row=2, column=i, value=h)
    style_header_row(ws, 2, len(headers))
    ws.row_dimensions[2].height = 20

    # Write Data
    row_num = 3
    for r in responses:
        details_map = {d.field_id: d.value for d in r.details if d.is_active}
        
        row_vals = [
            r.id,
            r.submission_date.strftime('%Y-%m-%d %H:%M'),
            r.ip_address or 'Anonymous',
            r.browser or 'Unknown',
            r.device or 'Unknown'
        ]
        for f in active_fields:
            val = details_map.get(f.id, "")
            # Skip base64 signatures/files binary paths in Excel cells
            if val and val.startswith('data:image/'):
                val = "[Signature Uploaded]"
            elif val and val.startswith('/static/uploads/'):
                val = "[File Uploaded]"
            row_vals.append(val or "")
            
        for col_idx, val in enumerate(row_vals, 1):
            ws.cell(row=row_num, column=col_idx, value=val)
            
        style_data_row(ws, row_num, len(headers), alt=(row_num % 2 == 0))
        ws.row_dimensions[row_num].height = 18
        row_num += 1

    auto_col_width(ws)
    log_activity('Export Survey Responses', f"Survey ID: {survey.id}")
    return make_workbook_response(wb, f"survey_{survey_id}_responses.xlsx")

@survey_bp.route('/responses/share-email', methods=['POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def share_survey_email():
    try:
        data = request.get_json() or {}
        emails = [e.strip() for e in data.get('emails', '').split(',') if e.strip()]
        survey_id = data.get('survey_id')
        survey = Survey.query.filter_by(id=survey_id, is_active=True).first_or_404()
        
        if not emails:
            return jsonify({'success': False, 'error': 'No valid recipient email address entered.'}), 400
            
        survey_url = url_for('survey.public_survey', token=survey.token, _external=True, _scheme='https')
        
        from app.utils.email import send_system_email
        
        subject = f"Invitation to fill survey: {survey.name}"
        html_body = f"""
        <div style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto; padding: 20px; border: 1px solid #e0e0e0; border-radius: 8px;">
            <h3 style="color: #1e3a8a;">{survey.name}</h3>
            <p>You have been invited to complete a survey for <strong>{g.tenant.name if g.tenant else 'our facility'}</strong>.</p>
            <p>{survey.description or ''}</p>
            <div style="text-align: center; margin: 30px 0;">
                <a href="{survey_url}" style="background-color: #0d6efd; color: #ffffff; padding: 12px 24px; text-decoration: none; font-weight: bold; border-radius: 6px; display: inline-block;">Start Survey</a>
            </div>
            <hr style="border: none; border-top: 1px solid #eeeeee;" />
            <p style="font-size: 0.8rem; color: #666666;">If the button doesn't work, copy and paste this link in your browser: <br/>{survey_url}</p>
        </div>
        """
        
        # Send emails
        for recipient in emails:
            try:
                send_system_email(recipient_email=recipient, subject=subject, html_body=html_body, tenant_id=g.tenant_id)
            except Exception as mail_err:
                current_app.logger.error(f"Error sending share email to {recipient}: {mail_err}")
                
        return jsonify({'success': True, 'message': f'Survey shared successfully with {len(emails)} recipients.'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


# ══════════════════════════════════════════════════════════════════════════════
# PUBLIC SURVEY SUBMISSION
# ══════════════════════════════════════════════════════════════════════════════

@survey_bp.route('/public/<token>', methods=['GET', 'POST'])
@csrf.exempt # CSRF is handled manually or WTForms inside session cookie
def public_survey(token):
    # Fetch survey bypassing current tenant filter
    survey = Survey.query.execution_options(skip_tenant_filter=True).filter_by(token=token, is_active=True).first_or_404()
    
    # 1. Tenant context resolution
    g.tenant_id = survey.tenant_id
    g.tenant = Tenant.query.execution_options(skip_tenant_filter=True).get(survey.tenant_id)
    
    # Validation checks
    now = get_current_date()
    if survey.status != 'Active':
        return render_template('survey/public_error.html', error_title="Survey Inactive", error_desc="This survey is currently inactive and not accepting responses."), 403
    if survey.start_date and survey.start_date > now:
        return render_template('survey/public_error.html', error_title="Survey Not Started", error_desc=f"This survey will start accepting responses on {survey.start_date.strftime('%Y-%m-%d %H:%M')}."), 403
    if survey.end_date and survey.end_date < now:
        return render_template('survey/public_error.html', error_title="Survey Expired", error_desc="This survey has expired and is no longer accepting responses."), 403

    # Feature toggle check
    if 'communication' not in g.tenant.get_features_list():
        return render_template('survey/public_error.html', error_title="Access Restricted", error_desc="The survey module is disabled for this organization."), 403

    # Load active fields
    active_fields = SurveyField.query.filter_by(survey_id=survey.id, is_active=True).order_by(SurveyField.display_order).all()

    if request.method == 'GET':
        return render_template('survey/public_survey.html', survey=survey, active_fields=active_fields)

    # 2. POST Handler (Submission)
    try:
        ip_addr = request.headers.get('X-Forwarded-For', request.remote_addr)
        
        # IP Rate Limiting Check: 1 submission per 10 seconds per IP
        ten_sec_ago = now - timedelta(seconds=10)
        recent_sub = SurveyResponse.query.filter_by(survey_id=survey.id, ip_address=ip_addr).filter(
            SurveyResponse.submission_date >= ten_sec_ago
        ).count()
        if recent_sub > 0:
            return jsonify({'success': False, 'error': 'Rate limit exceeded. Please wait a few seconds before submitting again.'}), 429

        # Double Check Single Response Limit (if restricted by browser cookie or session)
        if not survey.allow_multiple_responses:
            submission_cookie = request.cookies.get(f'survey_sub_{survey.id}')
            if submission_cookie == 'submitted':
                return jsonify({'success': False, 'error': 'You have already submitted a response to this survey.'}), 400

        # Validate answers (Required check)
        form_data = request.form
        files_data = request.files
        
        # Check security file validation & size limit
        allowed_extensions = {'png', 'jpg', 'jpeg', 'gif', 'pdf', 'doc', 'docx', 'xls', 'xlsx', 'txt'}
        max_file_size = 5 * 1024 * 1024  # 5MB
        
        # Start response registration
        browser, device, ua = parse_user_agent(request.headers.get('User-Agent', ''))
        
        response = SurveyResponse(
            survey_id=survey.id,
            ip_address=ip_addr if not survey.is_anonymous else 'Anonymous',
            browser=browser,
            device=device,
            user_agent=ua if not survey.is_anonymous else None,
            submission_date=now
        )
        db.session.add(response)
        db.session.flush() # Populate response.id

        for field in active_fields:
            if field.field_type == 'section_header':
                continue
                
            val = None
            
            if field.field_type == 'file':
                file_obj = files_data.get(f'field_{field.id}')
                if file_obj and file_obj.filename:
                    # Validate File Size
                    file_obj.seek(0, os.SEEK_END)
                    size = file_obj.tell()
                    file_obj.seek(0)
                    if size > max_file_size:
                        return jsonify({'success': False, 'error': f"File '{file_obj.filename}' exceeds maximum allowed size of 5MB."}), 400
                        
                    # Validate File Extension
                    ext = file_obj.filename.rsplit('.', 1)[-1].lower() if '.' in file_obj.filename else ''
                    if ext not in allowed_extensions:
                        return jsonify({'success': False, 'error': f"File extension '.{ext}' is not allowed."}), 400

                    # Save File
                    abs_dir = os.path.join(current_app.config['UPLOAD_FOLDER'], 'surveys', str(survey.id))
                    os.makedirs(abs_dir, exist_ok=True)
                    
                    safe_name = f"{secrets.token_hex(8)}_{secure_filename(file_obj.filename)}"
                    abs_path = os.path.join(abs_dir, safe_name)
                    file_obj.save(abs_path)
                    
                    val = f"/static/uploads/surveys/{survey.id}/{safe_name}"
                elif field.is_required:
                    return jsonify({'success': False, 'error': f"Field '{field.label}' is required."}), 400
                    
            elif field.field_type == 'signature':
                sig_data = form_data.get(f'field_{field.id}')
                if sig_data and sig_data.startswith('data:image/png;base64,'):
                    # Save base64 signature image as a file
                    import base64
                    header, encoded = sig_data.split(",", 1)
                    binary_data = base64.b64decode(encoded)
                    
                    abs_dir = os.path.join(current_app.config['UPLOAD_FOLDER'], 'surveys', 'signatures')
                    os.makedirs(abs_dir, exist_ok=True)
                    
                    filename = f"sig_{response.id}_{secrets.token_hex(4)}.png"
                    abs_path = os.path.join(abs_dir, filename)
                    with open(abs_path, 'wb') as f:
                        f.write(binary_data)
                        
                    val = f"/static/uploads/surveys/signatures/{filename}"
                elif field.is_required:
                    return jsonify({'success': False, 'error': f"Signature for '{field.label}' is required."}), 400
                    
            elif field.field_type == 'checkbox':
                # Checkbox values might be list of strings
                vals = form_data.getlist(f'field_{field.id}')
                if vals:
                    val = json.dumps(vals)
                elif field.is_required:
                    return jsonify({'success': False, 'error': f"Field '{field.label}' is required."}), 400
                    
            elif field.field_type == 'multiselect':
                vals = form_data.getlist(f'field_{field.id}')
                if vals:
                    val = json.dumps(vals)
                elif field.is_required:
                    return jsonify({'success': False, 'error': f"Field '{field.label}' is required."}), 400
                    
            else:
                # Text, Date, Rating, etc.
                val = form_data.get(f'field_{field.id}', '').strip()
                if not val and field.is_required:
                    return jsonify({'success': False, 'error': f"Field '{field.label}' is required."}), 400
                    
                # Apply validations
                if val:
                    if field.field_type == 'email':
                        import re
                        if not re.match(r'[^@]+@[^@]+\.[^@]+', val):
                            return jsonify({'success': False, 'error': f"'{val}' is not a valid email address."}), 400
                    elif field.field_type == 'mobile':
                        import re
                        if not re.match(r'^[0-9]{10}$', val):
                            return jsonify({'success': False, 'error': f"Mobile number must be exactly 10 numeric digits."}), 400
                    elif field.field_type == 'number':
                        try:
                            int(val)
                        except ValueError:
                            return jsonify({'success': False, 'error': f"Field '{field.label}' must be an integer."}), 400
                    elif field.field_type == 'decimal':
                        try:
                            float(val)
                        except ValueError:
                            return jsonify({'success': False, 'error': f"Field '{field.label}' must be a decimal number."}), 400

            # Save detail record
            if val is not None:
                detail = SurveyResponseDetail(
                    response_id=response.id,
                    field_id=field.id,
                    value=val
                )
                db.session.add(detail)

        db.session.commit()
        
        # Log Submission Audit
        log_activity('Submit Survey Response', f"Survey ID: {survey.id}")
        
        res = jsonify({'success': True, 'message': survey.thank_you_message})
        if not survey.allow_multiple_responses:
            # Set cookie to restrict multiple responses
            res.set_cookie(f'survey_sub_{survey.id}', 'submitted', max_age=365*24*60*60, httponly=True, secure=True, samesite='Lax')
            
        return res
        
    except Exception as e:
        db.session.rollback()
        current_app.logger.error(f"Error submitting survey responses: {e}")
        return jsonify({'success': False, 'error': str(e)}), 500

def secure_filename(filename):
    """Fallback secure filename generator."""
    import re
    cleaned = re.sub(r'[^a-zA-Z0-9_\.\-]', '_', filename)
    return cleaned.strip('_')
