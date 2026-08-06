from flask import Blueprint, request, redirect, url_for, flash, send_file, current_app
from flask_login import login_required, current_user
from app.models import db, Cluster, Tower, Flat, Resident, Facility
from sqlalchemy.orm import joinedload
from app.routes.auth import log_activity
from functools import wraps
from app.utils.helpers import sort_towers
from werkzeug.security import generate_password_hash
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
import io
from datetime import datetime

excel_bp = Blueprint('excel', __name__)


# ─── RBAC Helper ────────────────────────────────────────────────────────────

def roles_required(*roles):
    def decorator(f):
        @wraps(f)
        def wrapped(*args, **kwargs):
            from flask import abort
            if not current_user.is_authenticated or current_user.role not in roles:
                abort(403)
            return f(*args, **kwargs)
        return wrapped
    return decorator


# ─── Styling Helper ─────────────────────────────────────────────────────────

HEADER_FILL  = PatternFill("solid", fgColor="1E3A5F")
HEADER_FONT  = Font(color="FFFFFF", bold=True, size=10)
SUBHDR_FILL  = PatternFill("solid", fgColor="E8F0FE")
SUBHDR_FONT  = Font(bold=True, size=9, color="1E3A5F")
CENTER       = Alignment(horizontal="center", vertical="center", wrap_text=True)
LEFT         = Alignment(horizontal="left",   vertical="center", wrap_text=True)
THIN_BORDER  = Border(
    left=Side(style="thin"), right=Side(style="thin"),
    top=Side(style="thin"),  bottom=Side(style="thin")
)
DATA_FONT    = Font(size=9)
DATA_FILL_ALT = PatternFill("solid", fgColor="F8FAFF")
DATA_FILL_DEF = PatternFill("solid", fgColor="FFFFFF")

def style_header_row(ws, row_num, cols):
    for col_idx in range(1, cols + 1):
        cell = ws.cell(row=row_num, column=col_idx)
        cell.fill  = HEADER_FILL
        cell.font  = HEADER_FONT
        cell.alignment = CENTER
        cell.border    = THIN_BORDER

def style_sub_header_row(ws, row_num, cols):
    for col_idx in range(1, cols + 1):
        cell = ws.cell(row=row_num, column=col_idx)
        cell.fill  = SUBHDR_FILL
        cell.font  = SUBHDR_FONT
        cell.alignment = CENTER
        cell.border    = THIN_BORDER

def style_data_row(ws, row_num, cols, alt=False):
    fill = DATA_FILL_ALT if alt else DATA_FILL_DEF
    for col_idx in range(1, cols + 1):
        cell = ws.cell(row=row_num, column=col_idx)
        cell.fill      = fill
        cell.font      = DATA_FONT
        cell.alignment = LEFT
        cell.border    = THIN_BORDER

def auto_col_width(ws, min_width=12, max_width=45):
    for col in ws.columns:
        max_len = 0
        col_letter = get_column_letter(col[0].column)
        for cell in col:
            try:
                max_len = max(max_len, len(str(cell.value or "")))
            except Exception:
                pass
        ws.column_dimensions[col_letter].width = max(min_width, min(max_len + 4, max_width))

def make_workbook_response(wb, filename):
    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    return send_file(
        output,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name=filename
    )


# ══════════════════════════════════════════════════════════════════════════════
# CLUSTERS  –  Export & Import
# ══════════════════════════════════════════════════════════════════════════════

@excel_bp.route('/clusters/export')
@login_required
@roles_required('SUPER ADMIN')
def export_clusters():
    clusters = Cluster.query.order_by(Cluster.id).all()
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Clusters"

    # Title row
    ws.merge_cells("A1:D1")
    title_cell = ws["A1"]
    title_cell.value = "Cluster Facilities Management Software – Cluster Master Data"
    title_cell.font  = Font(bold=True, size=12, color="1E3A5F")
    title_cell.alignment = CENTER
    ws.row_dimensions[1].height = 22

    # Header
    headers = ["Cluster ID", "Cluster Name", "Description", "Status"]
    for i, h in enumerate(headers, 1):
        ws.cell(row=2, column=i, value=h)
    style_header_row(ws, 2, len(headers))
    ws.row_dimensions[2].height = 18

    # Data
    for idx, c in enumerate(clusters, 1):
        row = 2 + idx
        ws.cell(row=row, column=1, value=c.id)
        ws.cell(row=row, column=2, value=c.name)
        ws.cell(row=row, column=3, value=c.description or "")
        ws.cell(row=row, column=4, value=c.status)
        style_data_row(ws, row, len(headers), alt=(idx % 2 == 0))

    auto_col_width(ws)
    log_activity("Export Clusters Excel", f"{len(clusters)} rows exported")
    return make_workbook_response(wb, f"clusters_export_{datetime.today().strftime('%Y%m%d')}.xlsx")


@excel_bp.route('/clusters/import', methods=['POST'])
@login_required
@roles_required('SUPER ADMIN')
def import_clusters():
    file = request.files.get('excel_file')
    if not file or not file.filename.endswith('.xlsx'):
        flash("Please upload a valid .xlsx file.", "danger")
        return redirect(url_for('masters.list_clusters'))

    try:
        wb = openpyxl.load_workbook(file)
        ws = wb.active
        created = updated = skipped = 0

        for row in ws.iter_rows(min_row=3, values_only=True):
            if not row[1]:
                continue
            name   = str(row[1]).strip()
            desc   = str(row[2]).strip() if row[2] else ""
            status = str(row[3]).strip() if row[3] else "Active"

            existing = Cluster.query.filter_by(name=name).first()
            if existing:
                existing.description = desc
                existing.status = status
                updated += 1
            else:
                db.session.add(Cluster(name=name, description=desc, status=status))
                created += 1

        db.session.commit()
        
        # Clear default cluster cache to reflect changes immediately
        from app import clear_default_cluster_cache
        clear_default_cluster_cache()
        
        log_activity("Import Clusters Excel", f"Created:{created}, Updated:{updated}")
        flash(f"Import complete — {created} created, {updated} updated, {skipped} skipped.", "success")
    except Exception as e:
        db.session.rollback()
        flash(f"Import failed: {str(e)}", "danger")

    return redirect(url_for('masters.list_clusters'))


# ══════════════════════════════════════════════════════════════════════════════
# TOWERS  –  Export & Import
# ══════════════════════════════════════════════════════════════════════════════

@excel_bp.route('/towers/export')
@login_required
@roles_required('SUPER ADMIN')
def export_towers():
    towers = Tower.query.options(
        joinedload(Tower.cluster)
    ).all()
    import re
    def export_sort_key(t):
        match = re.match(r'^T(\d+)$', t.name, re.IGNORECASE)
        tower_order = (0, int(match.group(1))) if match else (1, t.name.lower())
        return (t.cluster_id, tower_order)
    towers = sorted(towers, key=export_sort_key)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Towers"

    ws.merge_cells("A1:E1")
    title_cell = ws["A1"]
    title_cell.value = "Cluster Facilities Management Software – Tower Master Data"
    title_cell.font  = Font(bold=True, size=12, color="1E3A5F")
    title_cell.alignment = CENTER
    ws.row_dimensions[1].height = 22

    headers = ["Tower ID", "Cluster Name", "Tower Name", "Floors Count", "Status"]
    for i, h in enumerate(headers, 1):
        ws.cell(row=2, column=i, value=h)
    style_header_row(ws, 2, len(headers))

    for idx, t in enumerate(towers, 1):
        row = 2 + idx
        ws.cell(row=row, column=1, value=t.id)
        ws.cell(row=row, column=2, value=t.cluster.name)
        ws.cell(row=row, column=3, value=t.name)
        ws.cell(row=row, column=4, value=t.floors_count)
        ws.cell(row=row, column=5, value=t.status)
        style_data_row(ws, row, len(headers), alt=(idx % 2 == 0))

    auto_col_width(ws)
    log_activity("Export Towers Excel", f"{len(towers)} rows exported")
    return make_workbook_response(wb, f"towers_export_{datetime.today().strftime('%Y%m%d')}.xlsx")


@excel_bp.route('/towers/import', methods=['POST'])
@login_required
@roles_required('SUPER ADMIN')
def import_towers():
    file = request.files.get('excel_file')
    if not file or not file.filename.endswith('.xlsx'):
        flash("Please upload a valid .xlsx file.", "danger")
        return redirect(url_for('masters.list_towers'))

    try:
        wb = openpyxl.load_workbook(file)
        ws = wb.active
        created = updated = skipped = 0

        for row in ws.iter_rows(min_row=3, values_only=True):
            if not row[2]:
                continue
            cluster_name = str(row[1]).strip() if row[1] else ""
            tower_name   = str(row[2]).strip()
            floors_count = int(row[3]) if row[3] else 15
            status       = str(row[4]).strip() if row[4] else "Active"

            cluster = Cluster.query.filter_by(name=cluster_name).first()
            if not cluster:
                skipped += 1
                continue

            existing = Tower.query.filter_by(name=tower_name, cluster_id=cluster.id).first()
            if existing:
                existing.floors_count = floors_count
                existing.status = status
                updated += 1
            else:
                db.session.add(Tower(name=tower_name, cluster_id=cluster.id, floors_count=floors_count, status=status))
                created += 1

        db.session.commit()
        log_activity("Import Towers Excel", f"Created:{created}, Updated:{updated}, Skipped:{skipped}")
        flash(f"Import complete — {created} created, {updated} updated, {skipped} skipped (cluster not found).", "success")
    except Exception as e:
        db.session.rollback()
        flash(f"Import failed: {str(e)}", "danger")

    return redirect(url_for('masters.list_towers'))


# ══════════════════════════════════════════════════════════════════════════════
# FLATS  –  Export & Import
# ══════════════════════════════════════════════════════════════════════════════

@excel_bp.route('/flats/export')
@login_required
@roles_required('SUPER ADMIN', 'admin')
def export_flats():
    flats = Flat.query.options(
        joinedload(Flat.cluster),
        joinedload(Flat.tower)
    ).order_by(Flat.cluster_id, Flat.tower_id, Flat.flat_number).all()
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Flats"

    headers = [
        "Flat ID", "Cluster", "Tower", "Flat Number", "Flat Type",
        "Area (sqft)", "Primary Owner", "Owner-1 (Agreement)", "Owner-2 (Agreement)",
        "Owner-3 (Agreement)", "Date of Possession", "Status",
        "Lender Name", "Lender Address", "Lender PAN/TAN",
        "Principal Amount (Lakhs)", "Tenure", "Owner PAN"
    ]

    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(headers))
    title_cell = ws["A1"]
    title_cell.value = "Cluster Facilities Management Software \u2013 Flat Master Data"
    title_cell.font  = Font(bold=True, size=12, color="1E3A5F")
    title_cell.alignment = CENTER
    ws.row_dimensions[1].height = 22

    for i, h in enumerate(headers, 1):
        ws.cell(row=2, column=i, value=h)
    style_header_row(ws, 2, len(headers))

    for idx, f in enumerate(flats, 1):
        row = 2 + idx
        ws.cell(row=row, column=1, value=f.id)
        ws.cell(row=row, column=2, value=f.cluster.name)
        ws.cell(row=row, column=3, value=f.tower.name)
        ws.cell(row=row, column=4, value=f.flat_number)
        ws.cell(row=row, column=5, value=f.flat_type)
        ws.cell(row=row, column=6, value=f.area)
        ws.cell(row=row, column=7, value=f.owner_name or '')
        ws.cell(row=row, column=8, value=f.owner_name_1 or '')
        ws.cell(row=row, column=9, value=f.owner_name_2 or '')
        ws.cell(row=row, column=10, value=f.owner_name_3 or '')
        ws.cell(row=row, column=11, value=f.possession_date or '')
        ws.cell(row=row, column=12, value=f.status)
        ws.cell(row=row, column=13, value=f.lender_name or '')
        ws.cell(row=row, column=14, value=f.lender_address or '')
        ws.cell(row=row, column=15, value=f.lender_pan_tan or '')
        ws.cell(row=row, column=16, value=f.principal_amount if f.principal_amount else '')
        ws.cell(row=row, column=17, value=f.tenure or '')
        ws.cell(row=row, column=18, value=f.owner_pan or '')
        style_data_row(ws, row, len(headers), alt=(idx % 2 == 0))

    auto_col_width(ws)
    log_activity("Export Flats Excel", f"{len(flats)} rows exported")
    return make_workbook_response(wb, f"flats_export_{datetime.today().strftime('%Y%m%d')}.xlsx")


@excel_bp.route('/flats/import', methods=['POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def import_flats():
    file = request.files.get('excel_file')
    if not file or not file.filename.endswith('.xlsx'):
        flash("Please upload a valid .xlsx file.", "danger")
        return redirect(url_for('masters.list_flats'))

    try:
        wb = openpyxl.load_workbook(file)
        ws = wb.active
        created = updated = skipped = 0

        for row in ws.iter_rows(min_row=3, values_only=True):
            if not row[4]:
                continue
            cluster_name = str(row[1]).strip() if row[1] else ""
            tower_name   = str(row[2]).strip() if row[2] else ""
            flat_number  = str(row[4]).strip()
            flat_type    = str(row[5]).strip() if row[5] else "2BHK"
            area         = int(row[6]) if row[6] else 1050
            owner_name   = str(row[7]).strip() if row[7] else "Owner"
            status       = str(row[8]).strip() if row[8] else "Vacant"

            cluster = Cluster.query.filter_by(name=cluster_name).first()
            tower   = Tower.query.filter_by(name=tower_name, cluster_id=cluster.id).first() if cluster else None

            if not cluster or not tower:
                skipped += 1
                continue

            existing = Flat.query.filter_by(flat_number=flat_number, tower_id=tower.id).first()
            if existing:
                existing.flat_type    = flat_type
                existing.area         = area
                existing.owner_name   = owner_name
                existing.status       = status
                updated += 1
            else:
                db.session.add(Flat(
                    flat_number=flat_number, flat_type=flat_type,
                    area=area, owner_name=owner_name, status=status,
                    tower_id=tower.id, cluster_id=cluster.id
                ))
                created += 1

        db.session.commit()
        log_activity("Import Flats Excel", f"Created:{created}, Updated:{updated}, Skipped:{skipped}")
        flash(f"Import complete — {created} created, {updated} updated, {skipped} skipped.", "success")
    except Exception as e:
        db.session.rollback()
        flash(f"Import failed: {str(e)}", "danger")

    return redirect(url_for('masters.list_flats'))


# ══════════════════════════════════════════════════════════════════════════════
# RESIDENTS  –  Export & Import
# ══════════════════════════════════════════════════════════════════════════════

@excel_bp.route('/residents/export')
@login_required
@roles_required('SUPER ADMIN', 'admin')
def export_residents():
    residents = Resident.query.options(
        joinedload(Resident.cluster),
        joinedload(Resident.tower),
        joinedload(Resident.flat)
    ).order_by(Resident.cluster_id, Resident.tower_id).all()
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Residents"

    headers = ["Resident ID", "Name", "Type", "Mobile", "Email",
               "Start", "End", "Pet",
               "Cluster", "Tower", "Flat Number",
               "Emergency Contact", "Status"]

    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(headers))
    title_cell = ws["A1"]
    title_cell.value = "Cluster Facilities Management Software – Resident Master Data"
    title_cell.font  = Font(bold=True, size=12, color="1E3A5F")
    title_cell.alignment = CENTER
    ws.row_dimensions[1].height = 22

    for i, h in enumerate(headers, 1):
        ws.cell(row=2, column=i, value=h)
    style_header_row(ws, 2, len(headers))

    for idx, r in enumerate(residents, 1):
        row = 2 + idx
        ws.cell(row=row, column=1,  value=r.id)
        ws.cell(row=row, column=2,  value=r.name)
        ws.cell(row=row, column=3,  value=r.type)
        ws.cell(row=row, column=4,  value=r.mobile)
        ws.cell(row=row, column=5,  value=r.email)
        ws.cell(row=row, column=6,  value=r.agreement_start_date or "")
        ws.cell(row=row, column=7,  value=r.agreement_end_date or "")
        ws.cell(row=row, column=8,  value=r.pet or "")
        ws.cell(row=row, column=9,  value=r.cluster.name)
        ws.cell(row=row, column=10, value=r.tower.name)
        ws.cell(row=row, column=11, value=r.flat.flat_number)
        ws.cell(row=row, column=12, value=r.emergency_contact or "")
        ws.cell(row=row, column=13, value=r.status)
        style_data_row(ws, row, len(headers), alt=(idx % 2 == 0))

    auto_col_width(ws)
    log_activity("Export Residents Excel", f"{len(residents)} rows exported")
    return make_workbook_response(wb, f"residents_export_{datetime.today().strftime('%Y%m%d')}.xlsx")


@excel_bp.route('/residents/import', methods=['POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def import_residents():
    file = request.files.get('excel_file')
    if not file or not file.filename.endswith('.xlsx'):
        flash("Please upload a valid .xlsx file.", "danger")
        return redirect(url_for('masters.list_residents'))

    try:
        from app.models import User
        wb = openpyxl.load_workbook(file)
        ws = wb.active
        created = updated = skipped = 0

        # Pre-fetch all parent entities to avoid N+1 queries in the loop
        all_clusters = {c.name.strip().lower(): c for c in Cluster.query.all() if c.name}
        
        all_towers = {}
        for t in Tower.query.all():
            if t.name:
                all_towers[(t.name.strip().lower(), t.cluster_id)] = t
                
        all_flats = {}
        for f in Flat.query.all():
            if f.flat_number:
                all_flats[(f.flat_number.strip().lower(), f.tower_id)] = f
                
        all_residents = {r.mobile.strip(): r for r in Resident.query.all() if r.mobile}
        
        all_users_by_username = {u.username.strip(): u for u in User.query.all() if u.username}
        all_users_by_email = {u.email.strip().lower(): u for u in User.query.all() if u.email}

        for row in ws.iter_rows(min_row=3, values_only=True):
            if not row[3]:          # mobile is required
                continue
            name      = str(row[1]).strip() if row[1] else ""
            r_type    = str(row[2]).strip() if row[2] else "Owner"
            mobile    = str(row[3]).strip()
            email     = str(row[4]).strip() if row[4] else f"{mobile}@cluster.com"
            clus_name = str(row[5]).strip().lower() if row[5] else ""
            tow_name  = str(row[6]).strip().lower() if row[6] else ""
            floor_num = int(row[7]) if row[7] else 1
            flat_num  = str(row[8]).strip().lower() if row[8] else ""
            emerg     = str(row[9]).strip() if row[9] else ""
            status    = str(row[10]).strip() if row[10] else "Active"

            cluster = all_clusters.get(clus_name)
            tower   = all_towers.get((tow_name, cluster.id)) if (cluster and tow_name) else None
            flat    = all_flats.get((flat_num, tower.id)) if (tower and flat_num) else None

            if not cluster or not tower or not flat:
                skipped += 1
                continue

            existing = all_residents.get(mobile)
            if existing:
                existing.name              = name
                existing.type              = r_type
                existing.email             = email
                existing.cluster_id        = cluster.id
                existing.tower_id          = tower.id
                existing.flat_id           = flat.id
                existing.emergency_contact = emerg
                existing.status            = status
                updated += 1
            else:
                user = all_users_by_username.get(mobile) or all_users_by_email.get(email.lower())
                if user:
                    user_id = user.id
                else:
                    user = User(
                        username=mobile, email=email,
                        password_hash=generate_password_hash(mobile),
                        role='users', status='Active'
                    )
                    db.session.add(user)
                    db.session.flush()
                    user_id = user.id
                    all_users_by_username[mobile] = user
                    all_users_by_email[email.lower()] = user

                new_res = Resident(
                    name=name, user_id=user_id,
                    cluster_id=cluster.id, tower_id=tower.id,
                    flat_id=flat.id,
                    type=r_type, mobile=mobile, email=email,
                    family_members="[]", vehicle_details='[{"type": "NA", "number": "NA"}]',
                    emergency_contact=emerg, status=status
                )
                db.session.add(new_res)
                created += 1
                all_residents[mobile] = new_res

        db.session.commit()
        log_activity("Import Residents Excel", f"Created:{created}, Updated:{updated}, Skipped:{skipped}")
        flash(f"Import complete — {created} created, {updated} updated, {skipped} skipped.", "success")
    except Exception as e:
        db.session.rollback()
        flash(f"Import failed: {str(e)}", "danger")

    return redirect(url_for('masters.list_residents'))


# ══════════════════════════════════════════════════════════════════════════════
# FACILITIES  –  Export & Import
# ══════════════════════════════════════════════════════════════════════════════

@excel_bp.route('/facilities/export')
@login_required
@roles_required('SUPER ADMIN', 'admin')
def export_facilities():
    facilities = Facility.query.order_by(Facility.name).all()
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Facilities"

    ws.merge_cells("A1:J1")
    title_cell = ws["A1"]
    title_cell.value = "Cluster Facilities Management Software – Facility Master Data"
    title_cell.font  = Font(bold=True, size=12, color="1E3A5F")
    title_cell.alignment = CENTER
    ws.row_dimensions[1].height = 22

    headers = ["ID", "Facility Name", "Code", "Capacity", "Opening Hour",
               "Closing Hour", "Slot (Mins)", "Booking Rules", "Maintenance Schedule", "Status"]
    for i, h in enumerate(headers, 1):
        ws.cell(row=2, column=i, value=h)
    style_header_row(ws, 2, len(headers))

    for idx, f in enumerate(facilities, 1):
        row = 2 + idx
        ws.cell(row=row, column=1,  value=f.id)
        ws.cell(row=row, column=2,  value=f.name)
        ws.cell(row=row, column=3,  value=f.code)
        ws.cell(row=row, column=4,  value=f.capacity)
        ws.cell(row=row, column=5,  value=f.opening_hour.strftime('%H:%M'))
        ws.cell(row=row, column=6,  value=f.closing_hour.strftime('%H:%M'))
        ws.cell(row=row, column=7,  value=f.slot_duration_mins)
        ws.cell(row=row, column=8,  value=f.booking_rules or "")
        ws.cell(row=row, column=9,  value=f.maintenance_schedule or "")
        ws.cell(row=row, column=10, value=f.status)
        style_data_row(ws, row, len(headers), alt=(idx % 2 == 0))

    auto_col_width(ws)
    log_activity("Export Facilities Excel", f"{len(facilities)} rows exported")
    return make_workbook_response(wb, f"facilities_export_{datetime.today().strftime('%Y%m%d')}.xlsx")


@excel_bp.route('/facilities/import', methods=['POST'])
@login_required
@roles_required('SUPER ADMIN')
def import_facilities():
    file = request.files.get('excel_file')
    if not file or not file.filename.endswith('.xlsx'):
        flash("Please upload a valid .xlsx file.", "danger")
        return redirect(url_for('masters.list_facilities'))

    try:
        from datetime import time as dtime
        wb = openpyxl.load_workbook(file)
        ws = wb.active
        created = updated = 0

        for row in ws.iter_rows(min_row=3, values_only=True):
            if not row[2]:   # code is required
                continue
            name     = str(row[1]).strip() if row[1] else ""
            code     = str(row[2]).strip().upper()
            capacity = int(row[3]) if row[3] else 10
            open_h   = str(row[4]).strip() if row[4] else "06:00"
            close_h  = str(row[5]).strip() if row[5] else "22:00"
            slot     = int(row[6]) if row[6] else 60
            rules    = str(row[7]).strip() if row[7] else ""
            maint    = str(row[8]).strip() if row[8] else ""
            status   = str(row[9]).strip() if row[9] else "Active"

            oh_parts = [int(x) for x in open_h.split(':')]
            ch_parts = [int(x) for x in close_h.split(':')]
            open_time  = dtime(oh_parts[0], oh_parts[1] if len(oh_parts)>1 else 0)
            close_time = dtime(ch_parts[0], ch_parts[1] if len(ch_parts)>1 else 0)

            existing = Facility.query.filter_by(code=code).first()
            if existing:
                existing.name                 = name
                existing.capacity             = capacity
                existing.opening_hour         = open_time
                existing.closing_hour         = close_time
                existing.slot_duration_mins   = slot
                existing.booking_rules        = rules
                existing.maintenance_schedule = maint
                existing.status               = status
                updated += 1
            else:
                db.session.add(Facility(
                    name=name, code=code, capacity=capacity,
                    opening_hour=open_time, closing_hour=close_time,
                    slot_duration_mins=slot, booking_rules=rules,
                    maintenance_schedule=maint, status=status
                ))
                created += 1

        db.session.commit()
        log_activity("Import Facilities Excel", f"Created:{created}, Updated:{updated}")
        flash(f"Import complete — {created} created, {updated} updated.", "success")
    except Exception as e:
        db.session.rollback()
        flash(f"Import failed: {str(e)}", "danger")

    return redirect(url_for('masters.list_facilities'))


@excel_bp.route('/sample/<entity>')
@login_required
def download_sample(entity):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = f"Sample {entity.capitalize()}"

    headers_map = {
        'clusters': ["Cluster ID", "Cluster Name", "Description", "Status"],
        'towers': ["Tower ID", "Cluster Name", "Tower Name", "Floors Count", "Status"],
        'flats': [
            "Flat ID", "Cluster", "Tower", "Flat Number", "Flat Type",
            "Area (sqft)", "Primary Owner", "Owner-1 (Agreement)", "Owner-2 (Agreement)",
            "Owner-3 (Agreement)", "Date of Possession", "Status",
            "Lender Name", "Lender Address", "Lender PAN/TAN",
            "Principal Amount (Lakhs)", "Tenure", "Owner PAN"
        ],
        'residents': [
            "Resident ID", "Name", "Type", "Mobile", "Email",
            "Start", "End", "Pet", "Cluster", "Tower", "Flat Number",
            "Emergency Contact", "Status"
        ],
        'facilities': ["ID", "Facility Name", "Code", "Capacity", "Opening Hour", "Closing Hour", "Slot (Mins)", "Booking Rules", "Maintenance Schedule", "Status"]
    }

    if entity not in headers_map:
        flash("Invalid sample format requested.", "danger")
        return redirect(url_for('masters.list_clusters'))

    headers = headers_map[entity]
    ws.merge_cells(f"A1:{get_column_letter(len(headers))}1")
    title_cell = ws["A1"]
    title_cell.value = f"Cluster Facilities Management Software – {entity.capitalize()} Master Data (SAMPLE)"
    title_cell.font  = Font(bold=True, size=12, color="1E3A5F")
    title_cell.alignment = CENTER
    ws.row_dimensions[1].height = 22

    # Mandatory headers mapping for styling
    mandatory_headers_set = {
        'residents': {"Name", "Type", "Mobile", "Cluster", "Tower", "Flat Number"},
        'flats': {"Cluster", "Tower", "Flat Number", "Flat Type", "Area (sqft)", "Primary Owner"}
    }
    
    # Custom light red background and dark red bold font for mandatory column headers
    MANDATORY_FILL = PatternFill("solid", fgColor="FEE2E2")
    MANDATORY_FONT = Font(color="DC2626", bold=True, size=10)

    for i, h in enumerate(headers, 1):
        cell = ws.cell(row=2, column=i, value=h)
        cell.fill  = HEADER_FILL
        cell.font  = HEADER_FONT
        cell.alignment = CENTER
        cell.border    = THIN_BORDER
        
        # Apply mandatory red formatting if applicable
        if entity in mandatory_headers_set and h in mandatory_headers_set[entity]:
            cell.fill = MANDATORY_FILL
            cell.font = MANDATORY_FONT

    auto_col_width(ws)

    return make_workbook_response(wb, f"sample_{entity}.xlsx")


# ─── Dynamic Import Wizard Endpoints ──────────────────────────────────────────
from flask import jsonify

def get_excel_headers(ws):
    row1 = [ws.cell(row=1, column=col).value for col in range(1, ws.max_column + 1)]
    if row1 and row1[0] and ("Cluster" in str(row1[0]) or "FMS" in str(row1[0]) or "Master" in str(row1[0]) or "Template" in str(row1[0]) or ws.cell(row=1, column=1).coordinate in ws.merged_cells):
        row2 = [ws.cell(row=2, column=col).value for col in range(1, ws.max_column + 1)]
        return [str(val).strip() for val in row2 if val is not None], 2
    return [str(val).strip() for val in row1 if val is not None], 1

@excel_bp.route('/import-wizard/<master_type>/parse', methods=['POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def wizard_parse(master_type):
    file = request.files.get('excel_file')
    if not file or not file.filename.endswith('.xlsx'):
        return jsonify({"success": False, "message": "Please upload a valid .xlsx file."}), 400

    try:
        wb = openpyxl.load_workbook(io.BytesIO(file.read()))
        ws = wb.active
        headers, header_row = get_excel_headers(ws)
        return jsonify({
            "success": True,
            "columns": headers,
            "header_row": header_row
        })
    except Exception as e:
        return jsonify({"success": False, "message": f"Failed to parse file: {str(e)}"}), 500


@excel_bp.route('/import-wizard/<master_type>/validate', methods=['POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def wizard_validate(master_type):
    file = request.files.get('excel_file')
    mapping_str = request.form.get('mapping')
    
    if not file or not file.filename.endswith('.xlsx'):
        return jsonify({"success": False, "message": "Invalid Excel file."}), 400
    if not mapping_str:
        return jsonify({"success": False, "message": "Field mapping is required."}), 400

    import json
    mapping = json.loads(mapping_str)

    try:
        wb = openpyxl.load_workbook(io.BytesIO(file.read()))
        ws = wb.active
        headers, header_row = get_excel_headers(ws)
        
        col_indices = {}
        for sys_field, col_name in mapping.items():
            if col_name in headers:
                col_indices[sys_field] = headers.index(col_name)

        errors = []
        valid_count = 0
        invalid_count = 0

        seen_mobiles = set()
        seen_flats = set()

        row_num = header_row
        for row_vals in ws.iter_rows(min_row=header_row + 1, values_only=True):
            row_num += 1
            if not any(row_vals):
                continue

            row_errors = []
            
            def get_val(sys_field):
                idx = col_indices.get(sys_field)
                if idx is not None and idx < len(row_vals):
                    val = row_vals[idx]
                    return str(val).strip() if val is not None else ""
                return ""

            if master_type == 'residents':
                name = get_val('name')
                r_type = get_val('type')
                mobile = get_val('mobile')
                email = get_val('email')
                clus_name = get_val('cluster')
                tow_name = get_val('tower')
                flat_num = get_val('flat_number')
                
                if not name:
                    row_errors.append("Resident Name is mandatory.")
                if not r_type:
                    row_errors.append("Resident Type is mandatory.")
                elif r_type.lower() not in ['owner', 'tenant']:
                    row_errors.append("Resident Type must be 'Owner' or 'Tenant'.")
                if not mobile:
                    row_errors.append("Mobile Number is mandatory.")
                else:
                    import re
                    if not re.match(r'^\+?[0-9]{10,15}$', mobile):
                        row_errors.append("Mobile Number format is invalid.")
                    elif mobile in seen_mobiles:
                        row_errors.append("Mobile Number is duplicated in this file.")
                    seen_mobiles.add(mobile)

                if email:
                    import re
                    if not re.match(r'^[^@]+@[^@]+\.[^@]+$', email):
                        row_errors.append("Email Address format is invalid.")

                if not clus_name:
                    row_errors.append("Cluster Name is mandatory.")
                if not tow_name:
                    row_errors.append("Tower Name is mandatory.")
                if not flat_num:
                    row_errors.append("Flat Number is mandatory.")

                cluster = None
                tower = None
                if clus_name:
                    cluster = Cluster.query.filter_by(name=clus_name).first()
                    if not cluster:
                        row_errors.append(f"Cluster '{clus_name}' does not exist in the database.")
                
                if cluster and tow_name:
                    tower = Tower.query.filter_by(name=tow_name, cluster_id=cluster.id).first()
                    if not tower:
                        row_errors.append(f"Tower '{tow_name}' does not exist in cluster '{clus_name}'.")

                if tower and flat_num:
                    flat = Flat.query.filter_by(flat_number=flat_num, tower_id=tower.id).first()
                    if not flat:
                        row_errors.append(f"Flat '{flat_num}' does not exist in tower '{tow_name}'.")

            elif master_type == 'flats':
                clus_name = get_val('cluster')
                tow_name = get_val('tower')
                flat_num = get_val('flat_number')
                flat_type = get_val('flat_type')
                area_str = get_val('area')
                owner_name = get_val('owner_name')

                if not clus_name:
                    row_errors.append("Cluster Name is mandatory.")
                if not tow_name:
                    row_errors.append("Tower Name is mandatory.")
                if not flat_num:
                    row_errors.append("Flat Number is mandatory.")
                if not flat_type:
                    row_errors.append("Flat Type is mandatory.")
                if not owner_name:
                    row_errors.append("Owner Name is mandatory.")
                
                if not area_str:
                    row_errors.append("Area (sqft) is mandatory.")
                else:
                    try:
                        area = int(area_str)
                        if area <= 0:
                            raise ValueError()
                    except ValueError:
                        row_errors.append("Area (sqft) must be a positive integer.")

                cluster = None
                tower = None
                if clus_name:
                    cluster = Cluster.query.filter_by(name=clus_name).first()
                    if not cluster:
                        row_errors.append(f"Cluster '{clus_name}' does not exist in the database.")
                
                if cluster and tow_name:
                    tower = Tower.query.filter_by(name=tow_name, cluster_id=cluster.id).first()
                    if not tower:
                        row_errors.append(f"Tower '{tow_name}' does not exist in cluster '{clus_name}'.")

                if tower and flat_num:
                    flat_key = (tower.id, flat_num)
                    if flat_key in seen_flats:
                        row_errors.append(f"Flat Number '{flat_num}' is duplicated in this file under Tower '{tow_name}'.")
                    seen_flats.add(flat_key)

            if row_errors:
                invalid_count += 1
                errors.append({
                    "row": row_num,
                    "message": " | ".join(row_errors)
                })
            else:
                valid_count += 1

        return jsonify({
            "success": True,
            "total_rows": valid_count + invalid_count,
            "valid_count": valid_count,
            "invalid_count": invalid_count,
            "errors": errors
        })
    except Exception as e:
        return jsonify({"success": False, "message": f"Validation failed: {str(e)}"}), 500


@excel_bp.route('/import-wizard/<master_type>/commit', methods=['POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def wizard_commit(master_type):
    file = request.files.get('excel_file')
    mapping_str = request.form.get('mapping')
    import_option = request.form.get('import_option', 'all')

    if not file or not file.filename.endswith('.xlsx'):
        return jsonify({"success": False, "message": "Invalid Excel file."}), 400
    if not mapping_str:
        return jsonify({"success": False, "message": "Field mapping is required."}), 400

    import json
    mapping = json.loads(mapping_str)

    try:
        from app.models import User
        wb = openpyxl.load_workbook(io.BytesIO(file.read()))
        ws = wb.active
        headers, header_row = get_excel_headers(ws)
        
        col_indices = {}
        for sys_field, col_name in mapping.items():
            if col_name in headers:
                col_indices[sys_field] = headers.index(col_name)

        created = updated = skipped = 0
        seen_mobiles = set()
        seen_flats = set()

        row_num = header_row
        for row_vals in ws.iter_rows(min_row=header_row + 1, values_only=True):
            row_num += 1
            if not any(row_vals):
                continue

            def get_val(sys_field):
                idx = col_indices.get(sys_field)
                if idx is not None and idx < len(row_vals):
                    val = row_vals[idx]
                    return str(val).strip() if val is not None else ""
                return ""

            row_errors = False
            
            if master_type == 'residents':
                name = get_val('name')
                r_type = get_val('type')
                mobile = get_val('mobile')
                email = get_val('email')
                clus_name = get_val('cluster')
                tow_name = get_val('tower')
                flat_num = get_val('flat_number')
                emerg = get_val('emergency_contact')
                status = get_val('status') or "Active"

                if not name or not r_type or not mobile or not clus_name or not tow_name or not flat_num:
                    row_errors = True
                
                cluster = Cluster.query.filter_by(name=clus_name).first() if not row_errors else None
                tower = Tower.query.filter_by(name=tow_name, cluster_id=cluster.id).first() if cluster else None
                flat = Flat.query.filter_by(flat_number=flat_num, tower_id=tower.id).first() if tower else None

                if not flat:
                    row_errors = True
                
                if mobile in seen_mobiles:
                    row_errors = True
                seen_mobiles.add(mobile)

                if row_errors:
                    skipped += 1
                    continue

                existing = Resident.query.filter_by(mobile=mobile).first()
                if existing:
                    existing.name              = name
                    existing.type              = r_type
                    if email:
                        existing.email         = email
                    existing.cluster_id        = cluster.id
                    existing.tower_id          = tower.id
                    existing.flat_id           = flat.id
                    existing.emergency_contact = emerg
                    existing.status            = status
                    updated += 1
                else:
                    if not email:
                        email = f"{mobile}@cluster.com"
                    user = User.query.filter(
                        (User.username == mobile) | (User.email == email)
                    ).first()
                    if user:
                        user_id = user.id
                    else:
                        user = User(
                            username=mobile, email=email,
                            password_hash=generate_password_hash(mobile),
                            role='users', status='Active'
                        )
                        db.session.add(user)
                        db.session.flush()
                        user_id = user.id

                    db.session.add(Resident(
                        name=name, user_id=user_id,
                        cluster_id=cluster.id, tower_id=tower.id,
                        flat_id=flat.id,
                        type=r_type, mobile=mobile, email=email,
                        family_members="[]", vehicle_details='[{"type": "NA", "number": "NA"}]',
                        emergency_contact=emerg, status=status
                    ))
                    created += 1

            elif master_type == 'flats':
                clus_name = get_val('cluster')
                tow_name = get_val('tower')
                flat_num = get_val('flat_number')
                flat_type = get_val('flat_type')
                area_str = get_val('area')
                owner_name = get_val('owner_name')
                status = get_val('status') or "Vacant"

                if not clus_name or not tow_name or not flat_num or not flat_type or not area_str or not owner_name:
                    row_errors = True

                cluster = Cluster.query.filter_by(name=clus_name).first() if not row_errors else None
                tower = Tower.query.filter_by(name=tow_name, cluster_id=cluster.id).first() if cluster else None

                if not tower:
                    row_errors = True

                try:
                    area = int(area_str)
                    if area <= 0:
                        row_errors = True
                except:
                    row_errors = True

                flat_key = (tower.id if tower else None, flat_num)
                if flat_key in seen_flats:
                    row_errors = True
                seen_flats.add(flat_key)

                if row_errors:
                    skipped += 1
                    continue

                existing = Flat.query.filter_by(flat_number=flat_num, tower_id=tower.id).first()
                if existing:
                    existing.flat_type    = flat_type
                    existing.area         = area
                    existing.owner_name   = owner_name
                    existing.status       = status
                    updated += 1
                else:
                    db.session.add(Flat(
                        flat_number=flat_num, flat_type=flat_type,
                        area=area, owner_name=owner_name, status=status,
                        tower_id=tower.id, cluster_id=cluster.id
                    ))
                    created += 1

        db.session.commit()
        log_activity(f"Import {master_type.capitalize()} Wizard Commit", f"Created:{created}, Updated:{updated}, Skipped:{skipped}")
        return jsonify({
            "success": True,
            "created": created,
            "updated": updated,
            "skipped": skipped
        })
    except Exception as e:
        db.session.rollback()
        return jsonify({"success": False, "message": f"Failed to commit data: {str(e)}"}), 500
