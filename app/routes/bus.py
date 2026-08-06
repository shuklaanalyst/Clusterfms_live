import os
import uuid
import json
from datetime import datetime, date, time, timedelta, UTC
from flask import Blueprint, render_template, redirect, url_for, flash, request, jsonify, g, current_app
from flask_login import login_required, current_user
from app import csrf
from app.models import (
    db, BusVendor, Bus, BusRoute, BusStop, BusSchedule,
    BusPassPackage, BusTicket, BusPass, BusScanLog,
    PaymentTransaction, AuditLog, Resident, User
)
from app.routes.auth import log_activity

bus_bp = Blueprint('bus', __name__)

# Helper to check Admin/Staff privileges for Bus Module
def is_bus_admin():
    if not current_user or not current_user.is_authenticated:
        return False
    return current_user.role in ('SUPER ADMIN', 'Super Admin', 'admin', 'Facility Manager', 'Developer', 'Sub-Developer')

# Helper to check Operator / Security Guard privileges
def is_bus_operator():
    if not current_user or not current_user.is_authenticated:
        return False
    return current_user.role in ('SUPER ADMIN', 'Super Admin', 'admin', 'Facility Manager', 'Developer', 'Sub-Developer', 'Security', 'Guard', 'Staff')


# ==============================================================================
# ADMIN PANEL ROUTES
# ==============================================================================

@bus_bp.route('/admin/dashboard')
@login_required
def admin_dashboard():
    if not is_bus_admin():
        flash('Access denied: Admin privileges required.', 'danger')
        return redirect(url_for('bus.index'))

    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)

    try:
        v_q = BusVendor.query
        b_q = Bus.query
        r_q = BusRoute.query
        s_q = BusSchedule.query
        t_q = BusTicket.query.filter_by(booking_status='Confirmed')
        p_q = BusPass.query.filter_by(status='Active')

        if tenant_id:
            v_q = v_q.filter_by(tenant_id=tenant_id)
            b_q = b_q.filter_by(tenant_id=tenant_id)
            r_q = r_q.filter_by(tenant_id=tenant_id)
            s_q = s_q.filter_by(tenant_id=tenant_id)
            t_q = t_q.filter_by(tenant_id=tenant_id)
            p_q = p_q.filter_by(tenant_id=tenant_id)

        total_vendors = v_q.count()
        total_buses = b_q.count()
        total_routes = r_q.count()
        total_schedules = s_q.count()
        active_tickets = t_q.count()
        active_passes = p_q.count()

        # Revenue calculations
        t_rev_q = db.session.query(db.func.sum(BusTicket.total_amount)).filter(BusTicket.booking_status == 'Confirmed', BusTicket.payment_status == 'Paid')
        p_rev_q = db.session.query(db.func.sum(BusPass.price)).filter(BusPass.payment_status == 'Paid')

        if tenant_id:
            t_rev_q = t_rev_q.filter(BusTicket.tenant_id == tenant_id)
            p_rev_q = p_rev_q.filter(BusPass.tenant_id == tenant_id)

        ticket_revenue = float(t_rev_q.scalar() or 0.0)
        pass_revenue = float(p_rev_q.scalar() or 0.0)
        total_revenue = ticket_revenue + pass_revenue

        # Recent activities
        recent_tickets_q = BusTicket.query.order_by(BusTicket.created_at.desc())
        recent_scans_q = BusScanLog.query.order_by(BusScanLog.scanned_at.desc())

        if tenant_id:
            recent_tickets_q = recent_tickets_q.filter_by(tenant_id=tenant_id)
            recent_scans_q = recent_scans_q.filter_by(tenant_id=tenant_id)

        recent_tickets = recent_tickets_q.limit(10).all()
        recent_scans = recent_scans_q.limit(10).all()

    except Exception as e:
        current_app.logger.error(f"Error loading Bus Admin Dashboard: {e}")
        db.session.rollback()
        total_vendors = total_buses = total_routes = total_schedules = active_tickets = active_passes = 0
        ticket_revenue = pass_revenue = total_revenue = 0.0
        recent_tickets = []
        recent_scans = []

    return render_template(
        'bus/admin/dashboard.html',
        total_vendors=total_vendors,
        total_buses=total_buses,
        total_routes=total_routes,
        total_schedules=total_schedules,
        active_tickets=active_tickets,
        active_passes=active_passes,
        ticket_revenue=ticket_revenue,
        pass_revenue=pass_revenue,
        total_revenue=total_revenue,
        recent_tickets=recent_tickets,
        recent_scans=recent_scans
    )


@bus_bp.route('/admin/vendors', methods=['GET', 'POST'])
@login_required
def admin_vendors():
    if not is_bus_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('bus.index'))

    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)

    if request.method == 'POST':
        vendor_name = request.form.get('vendor_name', '').strip()
        contact_person = request.form.get('contact_person', '').strip()
        phone = request.form.get('phone', '').strip()
        email = request.form.get('email', '').strip()
        address = request.form.get('address', '').strip()
        status = request.form.get('status', 'Active')

        if not vendor_name:
            flash('Vendor name is required.', 'warning')
        else:
            try:
                vendor = BusVendor(
                    vendor_name=vendor_name,
                    contact_person=contact_person,
                    phone=phone,
                    email=email,
                    address=address,
                    status=status,
                    tenant_id=tenant_id
                )
                db.session.add(vendor)
                db.session.commit()
                log_activity(current_user.id, f"Created Bus Vendor: {vendor_name}")
                flash(f"Bus Vendor '{vendor_name}' added successfully.", "success")
                return redirect(url_for('bus.admin_vendors'))
            except Exception as e:
                db.session.rollback()
                flash(f"Error creating vendor: {e}", "danger")

    query = BusVendor.query
    if tenant_id:
        query = query.filter_by(tenant_id=tenant_id)
    vendors = query.order_by(BusVendor.created_at.desc()).all()

    return render_template('bus/admin/vendors.html', vendors=vendors)


@bus_bp.route('/admin/vendors/edit/<int:vendor_id>', methods=['POST'])
@login_required
def edit_vendor(vendor_id):
    if not is_bus_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('bus.index'))

    vendor = BusVendor.query.get_or_404(vendor_id)
    vendor.vendor_name = request.form.get('vendor_name', vendor.vendor_name).strip()
    vendor.contact_person = request.form.get('contact_person', vendor.contact_person).strip()
    vendor.phone = request.form.get('phone', vendor.phone).strip()
    vendor.email = request.form.get('email', vendor.email).strip()
    vendor.address = request.form.get('address', vendor.address).strip()
    vendor.status = request.form.get('status', vendor.status)

    db.session.commit()
    log_activity(current_user.id, f"Updated Bus Vendor: {vendor.vendor_name}")
    flash(f"Vendor '{vendor.vendor_name}' updated successfully.", "success")
    return redirect(url_for('bus.admin_vendors'))


@bus_bp.route('/admin/vendors/delete/<int:vendor_id>', methods=['POST'])
@login_required
def delete_vendor(vendor_id):
    if not is_bus_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('bus.index'))

    vendor = BusVendor.query.get_or_404(vendor_id)
    name = vendor.vendor_name
    db.session.delete(vendor)
    db.session.commit()
    log_activity(current_user.id, f"Deleted Bus Vendor: {name}")
    flash(f"Vendor '{name}' deleted successfully.", "success")
    return redirect(url_for('bus.admin_vendors'))


@bus_bp.route('/admin/buses', methods=['GET', 'POST'])
@login_required
def admin_buses():
    if not is_bus_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('bus.index'))

    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)

    if request.method == 'POST':
        bus_number = request.form.get('bus_number', '').strip()
        registration_number = request.form.get('registration_number', '').strip()
        seating_capacity = int(request.form.get('seating_capacity', 40))
        bus_type = request.form.get('bus_type', 'AC Standard')
        vendor_id = request.form.get('vendor_id')
        driver_name = request.form.get('driver_name', '').strip()
        driver_phone = request.form.get('driver_phone', '').strip()
        status = request.form.get('status', 'Active')

        if not bus_number or not registration_number:
            flash('Bus Number and Registration Number are required.', 'warning')
        else:
            try:
                bus = Bus(
                    bus_number=bus_number,
                    registration_number=registration_number,
                    seating_capacity=seating_capacity,
                    bus_type=bus_type,
                    vendor_id=int(vendor_id) if vendor_id else None,
                    driver_name=driver_name,
                    driver_phone=driver_phone,
                    status=status,
                    tenant_id=tenant_id
                )
                db.session.add(bus)
                db.session.commit()
                log_activity(current_user.id, f"Added Bus: {bus_number} ({registration_number})")
                flash(f"Bus '{bus_number}' added to fleet successfully.", "success")
                return redirect(url_for('bus.admin_buses'))
            except Exception as e:
                db.session.rollback()
                flash(f"Error adding bus: {e}", "danger")

    b_query = Bus.query
    v_query = BusVendor.query.filter_by(status='Active')
    if tenant_id:
        b_query = b_query.filter_by(tenant_id=tenant_id)
        v_query = v_query.filter_by(tenant_id=tenant_id)

    buses = b_query.order_by(Bus.created_at.desc()).all()
    vendors = v_query.all()

    return render_template('bus/admin/buses.html', buses=buses, vendors=vendors)


@bus_bp.route('/admin/buses/edit/<int:bus_id>', methods=['POST'])
@login_required
def edit_bus(bus_id):
    if not is_bus_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('bus.index'))

    bus = Bus.query.get_or_404(bus_id)
    bus.bus_number = request.form.get('bus_number', bus.bus_number).strip()
    bus.registration_number = request.form.get('registration_number', bus.registration_number).strip()
    bus.seating_capacity = int(request.form.get('seating_capacity', bus.seating_capacity))
    bus.bus_type = request.form.get('bus_type', bus.bus_type)
    vendor_id = request.form.get('vendor_id')
    bus.vendor_id = int(vendor_id) if vendor_id else None
    bus.driver_name = request.form.get('driver_name', bus.driver_name).strip()
    bus.driver_phone = request.form.get('driver_phone', bus.driver_phone).strip()
    bus.status = request.form.get('status', bus.status)

    db.session.commit()
    log_activity(current_user.id, f"Updated Bus: {bus.bus_number}")
    flash(f"Bus '{bus.bus_number}' updated successfully.", "success")
    return redirect(url_for('bus.admin_buses'))


@bus_bp.route('/admin/buses/delete/<int:bus_id>', methods=['POST'])
@login_required
def delete_bus(bus_id):
    if not is_bus_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('bus.index'))

    bus = Bus.query.get_or_404(bus_id)
    bus_num = bus.bus_number
    db.session.delete(bus)
    db.session.commit()
    log_activity(current_user.id, f"Deleted Bus: {bus_num}")
    flash(f"Bus '{bus_num}' deleted successfully.", "success")
    return redirect(url_for('bus.admin_buses'))


@bus_bp.route('/admin/routes', methods=['GET', 'POST'])
@login_required
def admin_routes():
    if not is_bus_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('bus.index'))

    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)

    if request.method == 'POST':
        route_code = request.form.get('route_code', '').strip().upper()
        route_name = request.form.get('route_name', '').strip()
        start_point = request.form.get('start_point', '').strip()
        end_point = request.form.get('end_point', '').strip()
        try:
            distance_km = float(request.form.get('distance_km', 0.0))
        except ValueError:
            distance_km = 0.0
        try:
            estimated_duration_mins = int(request.form.get('estimated_duration_mins', 30))
        except ValueError:
            estimated_duration_mins = 30
        status = request.form.get('status', 'Active')

        if not route_code or not route_name or not start_point or not end_point:
            flash('All route header fields are required.', 'warning')
        else:
            try:
                route = BusRoute(
                    route_code=route_code,
                    route_name=route_name,
                    start_point=start_point,
                    end_point=end_point,
                    distance_km=distance_km,
                    estimated_duration_mins=estimated_duration_mins,
                    status=status,
                    tenant_id=tenant_id
                )
                db.session.add(route)
                db.session.flush()

                # Add default Origin and Destination stops
                stop_origin = BusStop(
                    route_id=route.id,
                    stop_name=start_point,
                    stop_sequence=1,
                    distance_from_start_km=0.0,
                    fare_from_origin=0.0,
                    status='Active',
                    tenant_id=tenant_id
                )
                stop_dest = BusStop(
                    route_id=route.id,
                    stop_name=end_point,
                    stop_sequence=2,
                    distance_from_start_km=distance_km,
                    fare_from_origin=50.0,
                    status='Active',
                    tenant_id=tenant_id
                )
                db.session.add_all([stop_origin, stop_dest])
                db.session.commit()

                log_activity(current_user.id, f"Created Bus Route: {route_code} ({route_name})")
                flash(f"Route '{route_code}' created with default origin/destination stops.", "success")
                return redirect(url_for('bus.admin_routes'))
            except Exception as e:
                db.session.rollback()
                flash(f"Error creating route: {e}", "danger")

    r_query = BusRoute.query
    if tenant_id:
        r_query = r_query.filter_by(tenant_id=tenant_id)
    routes = r_query.order_by(BusRoute.created_at.desc()).all()

    return render_template('bus/admin/routes.html', routes=routes)


@bus_bp.route('/admin/routes/edit/<int:route_id>', methods=['POST'])
@login_required
def edit_route(route_id):
    if not is_bus_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('bus.index'))

    route = BusRoute.query.get_or_404(route_id)
    route.route_code = request.form.get('route_code', route.route_code).strip().upper()
    route.route_name = request.form.get('route_name', route.route_name).strip()
    route.start_point = request.form.get('start_point', route.start_point).strip()
    route.end_point = request.form.get('end_point', route.end_point).strip()
    try:
        route.distance_km = float(request.form.get('distance_km', route.distance_km))
    except ValueError:
        pass
    try:
        route.estimated_duration_mins = int(request.form.get('estimated_duration_mins', route.estimated_duration_mins))
    except ValueError:
        pass
    route.status = request.form.get('status', route.status)

    db.session.commit()
    log_activity(current_user.id, f"Updated Bus Route: {route.route_code}")
    flash(f"Route '{route.route_code}' updated successfully.", "success")
    return redirect(url_for('bus.admin_routes'))


@bus_bp.route('/admin/routes/delete/<int:route_id>', methods=['POST'])
@login_required
def delete_route(route_id):
    if not is_bus_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('bus.index'))

    route = BusRoute.query.get_or_404(route_id)
    code = route.route_code
    db.session.delete(route)
    db.session.commit()
    log_activity(current_user.id, f"Deleted Bus Route: {code}")
    flash(f"Route '{code}' deleted successfully.", "success")
    return redirect(url_for('bus.admin_routes'))


@bus_bp.route('/admin/stops/add/<int:route_id>', methods=['POST'])
@login_required
def add_stop(route_id):
    if not is_bus_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('bus.index'))

    route = BusRoute.query.get_or_404(route_id)
    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)

    stop_name = request.form.get('stop_name', '').strip()
    stop_sequence = int(request.form.get('stop_sequence', 1))
    try:
        distance_km = float(request.form.get('distance_from_start_km', 0.0))
    except ValueError:
        distance_km = 0.0
    try:
        fare = float(request.form.get('fare_from_origin', 20.0))
    except ValueError:
        fare = 20.0

    if not stop_name:
        flash('Stop Name is required.', 'warning')
    else:
        stop = BusStop(
            route_id=route.id,
            stop_name=stop_name,
            stop_sequence=stop_sequence,
            distance_from_start_km=distance_km,
            fare_from_origin=fare,
            status='Active',
            tenant_id=tenant_id
        )
        db.session.add(stop)
        db.session.commit()
        log_activity(current_user.id, f"Added Stop '{stop_name}' to Route {route.route_code}")
        flash(f"Stop '{stop_name}' added to Route {route.route_code}.", "success")

    return redirect(url_for('bus.admin_routes'))


@bus_bp.route('/admin/stops/delete/<int:stop_id>', methods=['POST'])
@login_required
def delete_stop(stop_id):
    if not is_bus_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('bus.index'))

    stop = BusStop.query.get_or_404(stop_id)
    name = stop.stop_name
    db.session.delete(stop)
    db.session.commit()
    log_activity(current_user.id, f"Deleted Stop: {name}")
    flash(f"Stop '{name}' removed.", "success")
    return redirect(url_for('bus.admin_routes'))


@bus_bp.route('/admin/stops/edit/<int:stop_id>', methods=['POST'])
@login_required
def edit_stop(stop_id):
    if not is_bus_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('bus.index'))

    stop = BusStop.query.get_or_404(stop_id)
    stop_name = request.form.get('stop_name', '').strip()
    try:
        stop_sequence = int(request.form.get('stop_sequence', stop.stop_sequence))
    except ValueError:
        stop_sequence = stop.stop_sequence

    try:
        distance_km = float(request.form.get('distance_from_start_km', stop.distance_from_start_km or 0.0))
    except ValueError:
        distance_km = stop.distance_from_start_km or 0.0

    try:
        fare = float(request.form.get('fare_from_origin', stop.fare_from_origin or 0.0))
    except ValueError:
        fare = stop.fare_from_origin or 0.0

    if not stop_name:
        flash('Stop Name is required.', 'warning')
    else:
        stop.stop_name = stop_name
        stop.stop_sequence = stop_sequence
        stop.distance_from_start_km = distance_km
        stop.fare_from_origin = fare
        db.session.commit()
        log_activity(current_user.id, f"Updated Stop '{stop_name}' (ID #{stop.id})")
        flash(f"Stop '{stop_name}' updated successfully.", "success")

    return redirect(url_for('bus.admin_routes'))


@bus_bp.route('/admin/schedules', methods=['GET', 'POST'])
@login_required
def admin_schedules():
    if not is_bus_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('bus.index'))

    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)

    if request.method == 'POST':
        route_id = int(request.form.get('route_id', 0))
        bus_id = request.form.get('bus_id')
        dep_time_str = request.form.get('departure_time', '').strip()
        arr_time_str = request.form.get('arrival_time', '').strip()
        op_days = request.form.getlist('operating_days')
        status = request.form.get('status', 'Scheduled')

        if not route_id or not dep_time_str or not arr_time_str:
            flash('Route, Departure Time, and Arrival Time are required.', 'warning')
        else:
            try:
                dep_time = datetime.strptime(dep_time_str, '%H:%M').time()
                arr_time = datetime.strptime(arr_time_str, '%H:%M').time()
                days_csv = ",".join(op_days) if op_days else 'Mon,Tue,Wed,Thu,Fri,Sat,Sun'

                schedule = BusSchedule(
                    route_id=route_id,
                    bus_id=int(bus_id) if bus_id else None,
                    departure_time=dep_time,
                    arrival_time=arr_time,
                    operating_days=days_csv,
                    status=status,
                    tenant_id=tenant_id
                )
                db.session.add(schedule)
                db.session.commit()
                log_activity(current_user.id, f"Added Bus Schedule for Route ID {route_id}")
                flash("Bus schedule added successfully.", "success")
                return redirect(url_for('bus.admin_schedules'))
            except Exception as e:
                db.session.rollback()
                flash(f"Error adding schedule: {e}", "danger")

    s_query = BusSchedule.query
    r_query = BusRoute.query.filter_by(status='Active')
    b_query = Bus.query.filter_by(status='Active')

    if tenant_id:
        s_query = s_query.filter_by(tenant_id=tenant_id)
        r_query = r_query.filter_by(tenant_id=tenant_id)
        b_query = b_query.filter_by(tenant_id=tenant_id)

    schedules = s_query.order_by(BusSchedule.departure_time.asc()).all()
    routes = r_query.all()
    buses = b_query.all()

    return render_template('bus/admin/schedules.html', schedules=schedules, routes=routes, buses=buses)


@bus_bp.route('/admin/schedules/delete/<int:schedule_id>', methods=['POST'])
@login_required
def delete_schedule(schedule_id):
    if not is_bus_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('bus.index'))

    schedule = BusSchedule.query.get_or_404(schedule_id)
    db.session.delete(schedule)
    db.session.commit()
    log_activity(current_user.id, f"Deleted Bus Schedule ID: {schedule_id}")
    flash("Bus schedule deleted.", "success")
    return redirect(url_for('bus.admin_schedules'))


@bus_bp.route('/admin/pass-packages', methods=['GET', 'POST'])
@login_required
def admin_pass_packages():
    if not is_bus_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('bus.index'))

    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)

    if request.method == 'POST':
        package_name = request.form.get('package_name', '').strip()
        pass_type = request.form.get('pass_type', 'Monthly')
        duration_days = int(request.form.get('duration_days', 30))
        price = float(request.form.get('price', 500.0))
        discount_percent = float(request.form.get('discount_percent', 0.0))
        description = request.form.get('description', '').strip()
        status = request.form.get('status', 'Active')

        if not package_name:
            flash('Package Name is required.', 'warning')
        else:
            try:
                pkg = BusPassPackage(
                    package_name=package_name,
                    pass_type=pass_type,
                    duration_days=duration_days,
                    price=price,
                    discount_percent=discount_percent,
                    description=description,
                    status=status,
                    tenant_id=tenant_id
                )
                db.session.add(pkg)
                db.session.commit()
                log_activity(current_user.id, f"Created Bus Pass Package: {package_name}")
                flash(f"Pass Package '{package_name}' saved successfully.", "success")
                return redirect(url_for('bus.admin_pass_packages'))
            except Exception as e:
                db.session.rollback()
                flash(f"Error creating package: {e}", "danger")

    p_query = BusPassPackage.query
    if tenant_id:
        p_query = p_query.filter_by(tenant_id=tenant_id)

    packages = p_query.order_by(BusPassPackage.price.asc()).all()
    return render_template('bus/admin/pass_packages.html', packages=packages)


@bus_bp.route('/admin/pass-packages/delete/<int:package_id>', methods=['POST'])
@login_required
def delete_pass_package(package_id):
    if not is_bus_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('bus.index'))

    pkg = BusPassPackage.query.get_or_404(package_id)
    name = pkg.package_name
    db.session.delete(pkg)
    db.session.commit()
    log_activity(current_user.id, f"Deleted Bus Pass Package: {name}")
    flash(f"Pass Package '{name}' deleted.", "success")
    return redirect(url_for('bus.admin_pass_packages'))


@bus_bp.route('/admin/reports')
@login_required
def admin_reports():
    if not is_bus_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('bus.index'))

    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)

    try:
        t_query = BusTicket.query
        p_query = BusPass.query
        s_query = BusScanLog.query

        if tenant_id:
            t_query = t_query.filter_by(tenant_id=tenant_id)
            p_query = p_query.filter_by(tenant_id=tenant_id)
            s_query = s_query.filter_by(tenant_id=tenant_id)

        tickets = t_query.order_by(BusTicket.created_at.desc()).all()
        passes = p_query.order_by(BusPass.created_at.desc()).all()
        scan_logs = s_query.order_by(BusScanLog.scanned_at.desc()).limit(100).all()

    except Exception as e:
        current_app.logger.error(f"Error generating Bus Reports: {e}")
        db.session.rollback()
        tickets = []
        passes = []
        scan_logs = []

    return render_template(
        'bus/admin/reports.html',
        tickets=tickets,
        passes=passes,
        scan_logs=scan_logs
    )


@bus_bp.route('/admin/cancel-ticket/<int:ticket_id>', methods=['POST'])
@login_required
def cancel_ticket(ticket_id):
    if not is_bus_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('bus.index'))

    ticket = BusTicket.query.get_or_404(ticket_id)
    ticket.booking_status = 'Cancelled'
    ticket.payment_status = 'Refunded'

    if ticket.payment_transaction:
        ticket.payment_transaction.status = 'Refunded'

    db.session.commit()
    log_activity(current_user.id, f"Admin Cancelled Bus Ticket: {ticket.ticket_ref}")
    flash(f"Ticket '{ticket.ticket_ref}' has been cancelled and refunded.", "success")
    return redirect(url_for('bus.admin_reports'))


# ==============================================================================
# RESIDENT PORTAL ROUTES
# ==============================================================================

@bus_bp.route('/')
@login_required
def index():
    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)
    
    r_query = BusRoute.query.filter_by(status='Active')
    p_query = BusPassPackage.query.filter_by(status='Active')
    s_query = BusSchedule.query.filter_by(status='Scheduled')

    if tenant_id:
        r_query = r_query.filter_by(tenant_id=tenant_id)
        p_query = p_query.filter_by(tenant_id=tenant_id)
        s_query = s_query.filter_by(tenant_id=tenant_id)

    routes = r_query.all()
    pass_packages = p_query.order_by(BusPassPackage.price.asc()).all()
    schedules = s_query.order_by(BusSchedule.departure_time.asc()).all()

    active_user_passes = BusPass.query.filter_by(user_id=current_user.id, status='Active', payment_status='Paid').all()
    upcoming_user_tickets = BusTicket.query.filter(
        BusTicket.user_id == current_user.id,
        BusTicket.booking_status == 'Confirmed',
        BusTicket.travel_date >= date.today()
    ).order_by(BusTicket.travel_date.asc()).all()

    return render_template(
        'bus/resident/index.html',
        routes=routes,
        pass_packages=pass_packages,
        schedules=schedules,
        active_user_passes=active_user_passes,
        upcoming_user_tickets=upcoming_user_tickets,
        today_date=date.today().strftime('%Y-%m-%d')
    )


@bus_bp.route('/book-ticket', methods=['GET', 'POST'])
@login_required
def book_ticket():
    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)

    if request.method == 'POST':
        schedule_id = int(request.form.get('schedule_id', 0))
        origin_stop_id = int(request.form.get('origin_stop_id', 0))
        destination_stop_id = int(request.form.get('destination_stop_id', 0))
        travel_date_str = request.form.get('travel_date', '').strip()
        total_passengers = int(request.form.get('total_passengers', 1))

        if not schedule_id or not origin_stop_id or not destination_stop_id or not travel_date_str:
            flash('Please select all booking details.', 'warning')
            return redirect(url_for('bus.book_ticket'))

        try:
            travel_date_val = datetime.strptime(travel_date_str, '%Y-%m-%d').date()
        except ValueError:
            flash('Invalid travel date.', 'warning')
            return redirect(url_for('bus.book_ticket'))

        if travel_date_val < date.today():
            flash('Travel date cannot be in the past.', 'warning')
            return redirect(url_for('bus.book_ticket'))

        schedule = BusSchedule.query.get_or_404(schedule_id)
        origin_stop = BusStop.query.get_or_404(origin_stop_id)
        dest_stop = BusStop.query.get_or_404(destination_stop_id)

        fare_per_passenger = abs(float(dest_stop.fare_from_origin) - float(origin_stop.fare_from_origin))
        if fare_per_passenger <= 0:
            fare_per_passenger = float(dest_stop.fare_from_origin or 20.0)

        base_amount = fare_per_passenger * total_passengers
        taxes_amount = round(base_amount * 0.05, 2)
        total_amount = round(base_amount + taxes_amount, 2)

        bus_cap = schedule.bus.seating_capacity if schedule.bus else 40
        existing_booked = db.session.query(db.func.sum(BusTicket.total_passengers)).filter(
            BusTicket.schedule_id == schedule.id,
            BusTicket.travel_date == travel_date_val,
            BusTicket.booking_status == 'Confirmed'
        ).scalar() or 0

        if existing_booked + total_passengers > bus_cap:
            flash(f"Only {bus_cap - existing_booked} seats available on this schedule for {travel_date_str}.", "danger")
            return redirect(url_for('bus.book_ticket'))

        ticket_ref = f"TKT-BUS-{datetime.now(UTC).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
        qr_token = f"QR-BUS-TKT-{uuid.uuid4().hex[:16].upper()}"

        ticket = BusTicket(
            ticket_ref=ticket_ref,
            user_id=current_user.id,
            resident_id=current_user.resident.id if hasattr(current_user, 'resident') and current_user.resident else None,
            schedule_id=schedule.id,
            origin_stop_id=origin_stop.id,
            destination_stop_id=dest_stop.id,
            travel_date=travel_date_val,
            total_passengers=total_passengers,
            base_amount=base_amount,
            taxes_amount=taxes_amount,
            total_amount=total_amount,
            payment_status='Unpaid',
            booking_status='Pending',
            qr_code_token=qr_token,
            tenant_id=tenant_id
        )
        db.session.add(ticket)
        db.session.commit()

        return redirect(url_for('bus.checkout', order_type='ticket', order_id=ticket.id))

    r_query = BusRoute.query.filter_by(status='Active')
    s_query = BusSchedule.query.filter_by(status='Scheduled')

    if tenant_id:
        r_query = r_query.filter_by(tenant_id=tenant_id)
        s_query = s_query.filter_by(tenant_id=tenant_id)

    routes = r_query.all()
    schedules = s_query.all()

    return render_template(
        'bus/resident/book_ticket.html',
        routes=routes,
        schedules=schedules,
        today_date=date.today().strftime('%Y-%m-%d')
    )


@bus_bp.route('/buy-pass', methods=['GET', 'POST'])
@login_required
def buy_pass():
    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)

    if request.method == 'POST':
        package_id = int(request.form.get('package_id', 0))
        route_id = int(request.form.get('route_id', 0))
        start_date_str = request.form.get('start_date', '').strip()

        if not package_id or not start_date_str:
            flash('Please select pass package and start date.', 'warning')
            return redirect(url_for('bus.buy_pass'))

        try:
            start_date_val = datetime.strptime(start_date_str, '%Y-%m-%d').date()
        except ValueError:
            flash('Invalid start date.', 'warning')
            return redirect(url_for('bus.buy_pass'))

        if start_date_val < date.today():
            flash('Start date cannot be in the past.', 'warning')
            return redirect(url_for('bus.buy_pass'))

        package = BusPassPackage.query.get_or_404(package_id)
        end_date_val = start_date_val + timedelta(days=package.duration_days - 1)

        pass_ref = f"PASS-BUS-{datetime.now(UTC).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
        qr_token = f"QR-BUS-PASS-{uuid.uuid4().hex[:16].upper()}"

        bus_pass = BusPass(
            pass_ref=pass_ref,
            user_id=current_user.id,
            resident_id=current_user.resident.id if hasattr(current_user, 'resident') and current_user.resident else None,
            route_id=route_id if route_id else None,
            pass_package_id=package.id,
            start_date=start_date_val,
            end_date=end_date_val,
            price=package.price,
            payment_status='Unpaid',
            status='Active',
            qr_code_token=qr_token,
            tenant_id=tenant_id
        )
        db.session.add(bus_pass)
        db.session.commit()

        return redirect(url_for('bus.checkout', order_type='pass', order_id=bus_pass.id))

    p_query = BusPassPackage.query.filter_by(status='Active')
    r_query = BusRoute.query.filter_by(status='Active')

    if tenant_id:
        p_query = p_query.filter_by(tenant_id=tenant_id)
        r_query = r_query.filter_by(tenant_id=tenant_id)

    packages = p_query.order_by(BusPassPackage.price.asc()).all()
    routes = r_query.all()

    return render_template(
        'bus/resident/buy_pass.html',
        packages=packages,
        routes=routes,
        today_date=date.today().strftime('%Y-%m-%d')
    )


@bus_bp.route('/checkout/<order_type>/<int:order_id>')
@login_required
def checkout(order_type, order_id):
    if order_type == 'ticket':
        order = BusTicket.query.get_or_404(order_id)
        if order.user_id != current_user.id and not is_bus_admin():
            flash('Access denied.', 'danger')
            return redirect(url_for('bus.index'))
        amount = float(order.total_amount)
        item_title = f"Bus Ticket ({order.ticket_ref})"
    elif order_type == 'pass':
        order = BusPass.query.get_or_404(order_id)
        if order.user_id != current_user.id and not is_bus_admin():
            flash('Access denied.', 'danger')
            return redirect(url_for('bus.index'))
        amount = float(order.price)
        item_title = f"Bus Pass ({order.pass_ref})"
    else:
        flash('Invalid order type.', 'danger')
        return redirect(url_for('bus.index'))

    try:
        from app.routes.payments import get_active_payment_methods
        payment_methods = get_active_payment_methods()
    except Exception as e:
        payment_methods = [
            {'id': 'UPI', 'label': 'UPI Payment', 'sub': 'GPay, PhonePe, Paytm', 'icon': 'fa-solid fa-qrcode text-success', 'badge': 'Instant'},
            {'id': 'Cards', 'label': 'Credit & Debit Cards', 'sub': 'Visa, MasterCard, RuPay', 'icon': 'fa-solid fa-credit-card text-primary', 'badge': 'Popular'}
        ]

    return render_template(
        'bus/resident/checkout.html',
        order_type=order_type,
        order=order,
        amount=amount,
        item_title=item_title,
        payment_methods=payment_methods
    )


@bus_bp.route('/api/process-payment', methods=['POST'])
@login_required
def api_process_payment():
    data = request.get_json() or request.form
    order_type = data.get('order_type')
    order_id = int(data.get('order_id', 0))
    payment_method = data.get('payment_method', 'UPI')

    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)

    if order_type == 'ticket':
        ticket = BusTicket.query.get_or_404(order_id)
        if ticket.user_id != current_user.id and not is_bus_admin():
            return jsonify({'success': False, 'message': 'Unauthorized'}), 403

        txn_ref = f"TXN-BUS-{uuid.uuid4().hex[:8].upper()}"
        payment_txn = PaymentTransaction(
            transaction_ref=txn_ref,
            module_name='Bus Management',
            reference_id=str(ticket.id),
            gateway_name='Universal_Gateway',
            amount=ticket.total_amount,
            payment_method=payment_method,
            status='Paid',
            paid_at=datetime.now(UTC).replace(tzinfo=None),
            user_id=current_user.id,
            resident_id=current_user.resident.id if hasattr(current_user, 'resident') and current_user.resident else None,
            tenant_id=tenant_id
        )
        db.session.add(payment_txn)
        db.session.flush()

        ticket.payment_transaction_id = payment_txn.id
        ticket.payment_status = 'Paid'
        ticket.booking_status = 'Confirmed'
        db.session.commit()

        log_activity(current_user.id, f"Booked Bus Ticket: {ticket.ticket_ref}")
        return jsonify({
            'success': True,
            'redirect_url': url_for('bus.view_ticket', ticket_ref=ticket.ticket_ref)
        })

    elif order_type == 'pass':
        bus_pass = BusPass.query.get_or_404(order_id)
        if bus_pass.user_id != current_user.id and not is_bus_admin():
            return jsonify({'success': False, 'message': 'Unauthorized'}), 403

        txn_ref = f"TXN-BUSPASS-{uuid.uuid4().hex[:8].upper()}"
        payment_txn = PaymentTransaction(
            transaction_ref=txn_ref,
            module_name='Bus Management Pass',
            reference_id=str(bus_pass.id),
            gateway_name='Universal_Gateway',
            amount=bus_pass.price,
            payment_method=payment_method,
            status='Paid',
            paid_at=datetime.now(UTC).replace(tzinfo=None),
            user_id=current_user.id,
            resident_id=current_user.resident.id if hasattr(current_user, 'resident') and current_user.resident else None,
            tenant_id=tenant_id
        )
        db.session.add(payment_txn)
        db.session.flush()

        bus_pass.payment_transaction_id = payment_txn.id
        bus_pass.payment_status = 'Paid'
        bus_pass.status = 'Active'
        db.session.commit()

        log_activity(current_user.id, f"Purchased Bus Pass: {bus_pass.pass_ref}")
        return jsonify({
            'success': True,
            'redirect_url': url_for('bus.view_pass', pass_ref=bus_pass.pass_ref)
        })

    return jsonify({'success': False, 'message': 'Invalid order type'}), 400


@bus_bp.route('/my-passes-tickets')
@login_required
def my_passes_tickets():
    tickets = BusTicket.query.filter_by(user_id=current_user.id).order_by(BusTicket.created_at.desc()).all()
    passes = BusPass.query.filter_by(user_id=current_user.id).order_by(BusPass.created_at.desc()).all()

    return render_template('bus/resident/my_tickets.html', tickets=tickets, passes=passes)


@bus_bp.route('/view-ticket/<ticket_ref>')
@login_required
def view_ticket(ticket_ref):
    ticket = BusTicket.query.filter_by(ticket_ref=ticket_ref).first_or_404()
    if ticket.user_id != current_user.id and not is_bus_operator():
        flash('Access denied.', 'danger')
        return redirect(url_for('bus.index'))

    return render_template('bus/resident/ticket_pass_view.html', mode='ticket', entity=ticket)


@bus_bp.route('/view-pass/<pass_ref>')
@login_required
def view_pass(pass_ref):
    bus_pass = BusPass.query.filter_by(pass_ref=pass_ref).first_or_404()
    if bus_pass.user_id != current_user.id and not is_bus_operator():
        flash('Access denied.', 'danger')
        return redirect(url_for('bus.index'))

    return render_template('bus/resident/ticket_pass_view.html', mode='pass', entity=bus_pass)


# ==============================================================================
# SECURITY / OPERATOR QR BOARDING SCANNER
# ==============================================================================

@bus_bp.route('/scanner')
@login_required
def scanner():
    if not is_bus_operator():
        flash('Access denied: Operator privileges required.', 'danger')
        return redirect(url_for('bus.index'))

    return render_template('bus/operator/scanner.html')


@bus_bp.route('/api/validate-qr', methods=['POST'])
@login_required
def api_validate_qr():
    if not is_bus_operator():
        return jsonify({'success': False, 'status': 'UNAUTHORIZED', 'message': 'Operator credentials required'}), 403

    data = request.get_json() or request.form
    token = data.get('qr_token', '').strip()

    if not token:
        return jsonify({'success': False, 'status': 'INVALID', 'message': 'No QR token provided'}), 400

    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)

    ticket = BusTicket.query.filter_by(qr_code_token=token).first()
    if not ticket and token.startswith('TKT-'):
        ticket = BusTicket.query.filter_by(ticket_ref=token).first()

    if ticket:
        if ticket.payment_status != 'Paid':
            scan_log = BusScanLog(
                entity_type='Ticket',
                entity_reference=ticket.ticket_ref,
                scanned_by_id=current_user.id,
                scan_result='Unpaid',
                remarks='Payment not completed for ticket',
                tenant_id=tenant_id
            )
            db.session.add(scan_log)
            db.session.commit()
            p_name = f"{(ticket.resident.name if ticket.resident else (ticket.user.full_name or ticket.user.username))} ({ticket.user.username})" if ticket.user else "Resident"
            return jsonify({
                'success': False,
                'status': 'UNPAID',
                'title': 'Payment Pending',
                'message': f"Ticket {ticket.ticket_ref} is UNPAID.",
                'passenger_name': p_name
            })

        if ticket.is_used:
            scan_log = BusScanLog(
                entity_type='Ticket',
                entity_reference=ticket.ticket_ref,
                scanned_by_id=current_user.id,
                scan_result='Already Used',
                remarks=f"Scanned already at {ticket.scanned_at}",
                tenant_id=tenant_id
            )
            db.session.add(scan_log)
            db.session.commit()
            p_name = f"{(ticket.resident.name if ticket.resident else (ticket.user.full_name or ticket.user.username))} ({ticket.user.username})" if ticket.user else "Resident"
            return jsonify({
                'success': False,
                'status': 'ALREADY_USED',
                'title': 'Ticket Already Scanned',
                'message': f"Ticket {ticket.ticket_ref} was already used on {ticket.scanned_at.strftime('%d %b %H:%M') if ticket.scanned_at else 'earlier date'}.",
                'passenger_name': p_name
            })

        if ticket.travel_date != date.today():
            scan_log = BusScanLog(
                entity_type='Ticket',
                entity_reference=ticket.ticket_ref,
                scanned_by_id=current_user.id,
                scan_result='Invalid Date',
                remarks=f"Ticket travel date is {ticket.travel_date}, today is {date.today()}",
                tenant_id=tenant_id
            )
            db.session.add(scan_log)
            db.session.commit()
            p_name = f"{(ticket.resident.name if ticket.resident else (ticket.user.full_name or ticket.user.username))} ({ticket.user.username})" if ticket.user else "Resident"
            return jsonify({
                'success': False,
                'status': 'INVALID_DATE',
                'title': 'Date Mismatch',
                'message': f"Ticket valid for {ticket.travel_date.strftime('%d %b %Y')}, not today.",
                'passenger_name': p_name
            })

        ticket.is_used = True
        ticket.scanned_at = datetime.now(UTC).replace(tzinfo=None)
        ticket.booking_status = 'Used'

        scan_log = BusScanLog(
            entity_type='Ticket',
            entity_reference=ticket.ticket_ref,
            scanned_by_id=current_user.id,
            scan_result='Valid',
            remarks=f"Valid Boarding approved for {ticket.total_passengers} passenger(s)",
            tenant_id=tenant_id
        )
        db.session.add(scan_log)
        db.session.commit()

        p_name = f"{(ticket.resident.name if ticket.resident else (ticket.user.full_name or ticket.user.username))} ({ticket.user.username})" if ticket.user else "Resident"
        return jsonify({
            'success': True,
            'status': 'VALID',
            'title': 'Boarding Approved!',
            'message': f"Ticket {ticket.ticket_ref} verified. Passengers: {ticket.total_passengers}",
            'passenger_name': p_name,
            'route_info': f"{ticket.schedule.route.route_name if ticket.schedule and ticket.schedule.route else 'Bus Service'}"
        })

    bus_pass = BusPass.query.filter_by(qr_code_token=token).first()
    if not bus_pass and token.startswith('PASS-'):
        bus_pass = BusPass.query.filter_by(pass_ref=token).first()

    if bus_pass:
        today_val = date.today()

        if bus_pass.payment_status != 'Paid':
            scan_log = BusScanLog(
                entity_type='Pass',
                entity_reference=bus_pass.pass_ref,
                scanned_by_id=current_user.id,
                scan_result='Unpaid',
                remarks='Pass payment pending',
                tenant_id=tenant_id
            )
            db.session.add(scan_log)
            db.session.commit()
            pass_p_name = f"{(bus_pass.resident.name if bus_pass.resident else (bus_pass.user.full_name or bus_pass.user.username))} ({bus_pass.user.username})" if bus_pass.user else "Resident"
            return jsonify({
                'success': False,
                'status': 'UNPAID',
                'title': 'Pass Unpaid',
                'message': f"Pass {bus_pass.pass_ref} is UNPAID.",
                'passenger_name': pass_p_name
            })

        if not (bus_pass.start_date <= today_val <= bus_pass.end_date) or bus_pass.status != 'Active':
            scan_log = BusScanLog(
                entity_type='Pass',
                entity_reference=bus_pass.pass_ref,
                scanned_by_id=current_user.id,
                scan_result='Expired',
                remarks=f"Pass range {bus_pass.start_date} to {bus_pass.end_date}",
                tenant_id=tenant_id
            )
            db.session.add(scan_log)
            db.session.commit()
            pass_p_name = f"{(bus_pass.resident.name if bus_pass.resident else (bus_pass.user.full_name or bus_pass.user.username))} ({bus_pass.user.username})" if bus_pass.user else "Resident"
            return jsonify({
                'success': False,
                'status': 'EXPIRED',
                'title': 'Pass Expired',
                'message': f"Pass expired on {bus_pass.end_date.strftime('%d %b %Y')}.",
                'passenger_name': pass_p_name
            })

        scan_log = BusScanLog(
            entity_type='Pass',
            entity_reference=bus_pass.pass_ref,
            scanned_by_id=current_user.id,
            scan_result='Valid',
            remarks=f"Valid Pass scan. Expires {bus_pass.end_date}",
            tenant_id=tenant_id
        )
        db.session.add(scan_log)
        db.session.commit()

        pass_p_name = f"{(bus_pass.resident.name if bus_pass.resident else (bus_pass.user.full_name or bus_pass.user.username))} ({bus_pass.user.username})" if bus_pass.user else "Resident"
        return jsonify({
            'success': True,
            'status': 'VALID',
            'title': 'Valid Bus Pass!',
            'message': f"Active Pass ({bus_pass.package.package_name if bus_pass.package else 'Subscription'}) valid until {bus_pass.end_date.strftime('%d %b %Y')}.",
            'passenger_name': pass_p_name,
            'route_info': f"{bus_pass.route.route_name if bus_pass.route else 'All Society Routes'}"
        })

    scan_log = BusScanLog(
        entity_type='Unknown',
        entity_reference=token[:30],
        scanned_by_id=current_user.id,
        scan_result='Invalid QR',
        remarks='Token not found in system',
        tenant_id=tenant_id
    )
    db.session.add(scan_log)
    db.session.commit()

    return jsonify({
        'success': False,
        'status': 'INVALID',
        'title': 'Invalid QR Code',
        'message': 'No valid ticket or pass found for this QR token.'
    }), 404
