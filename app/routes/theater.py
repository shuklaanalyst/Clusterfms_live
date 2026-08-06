import os
import uuid
import json
from datetime import datetime, date, time, timedelta, UTC
from flask import Blueprint, render_template, redirect, url_for, flash, request, jsonify, g, current_app
from flask_login import login_required, current_user
from app import csrf
from app.models import (
    db, Theater, TheaterScreen, SeatCategory, ScreenSeat, MovieShow,
    ShowSchedule, ShowSeatPricing, SeatLock, TheaterBooking,
    TheaterBookingItem, TheaterSetting, PaymentTransaction, AuditLog, Resident
)
from app.routes.auth import log_activity

theater_bp = Blueprint('theater', __name__)

# Helper to check Admin/Staff privileges
def is_theater_admin():
    if not current_user or not current_user.is_authenticated:
        return False
    return current_user.role in ('SUPER ADMIN', 'Super Admin', 'admin', 'Facility Manager', 'Developer', 'Sub-Developer')

# ------------------------------------------------------------------------------
# ADMIN PANEL ROUTES
# ------------------------------------------------------------------------------

@theater_bp.route('/admin/dashboard')
@login_required
def admin_dashboard():
    if not is_theater_admin():
        flash('Access denied: Admin privileges required.', 'danger')
        return redirect(url_for('theater.index'))

    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)
    
    try:
        th_q = Theater.query
        sc_q = TheaterScreen.query
        mv_q = MovieShow.query.filter_by(status='Now Showing')
        bk_q = TheaterBooking.query.filter_by(booking_status='Confirmed')
        rc_q = TheaterBooking.query.order_by(TheaterBooking.created_at.desc())
        sc_sc_q = ShowSchedule.query.filter(ShowSchedule.show_date >= date.today()).order_by(ShowSchedule.show_date.asc(), ShowSchedule.start_time.asc())

        if tenant_id:
            th_q = th_q.filter_by(tenant_id=tenant_id)
            sc_q = sc_q.filter_by(tenant_id=tenant_id)
            mv_q = mv_q.filter_by(tenant_id=tenant_id)
            bk_q = bk_q.filter_by(tenant_id=tenant_id)
            rc_q = rc_q.filter_by(tenant_id=tenant_id)
            sc_sc_q = sc_sc_q.filter_by(tenant_id=tenant_id)

        total_theaters = th_q.count()
        total_screens = sc_q.count()
        active_movies = mv_q.count()
        total_bookings = bk_q.count()
        
        recent_bookings = rc_q.limit(10).all()
        upcoming_schedules = sc_sc_q.limit(10).all()

        rev_query = db.session.query(db.func.sum(TheaterBooking.total_amount)).filter(TheaterBooking.booking_status == 'Confirmed', TheaterBooking.payment_status == 'Paid')
        if tenant_id:
            rev_query = rev_query.filter(TheaterBooking.tenant_id == tenant_id)
        total_revenue = rev_query.scalar() or 0.0
    except Exception as e:
        import traceback
        with open("d:\\Projects\\clusterfms\\dashboard_error.log", "w") as f:
            traceback.print_exc(file=f)
        total_theaters = 0
        total_screens = 0
        active_movies = 0
        total_bookings = 0
        recent_bookings = []
        upcoming_schedules = []
        total_revenue = 0.0

    return render_template(
        'theater/admin/dashboard.html',
        total_theaters=total_theaters,
        total_screens=total_screens,
        active_movies=active_movies,
        total_bookings=total_bookings,
        total_revenue=total_revenue,
        recent_bookings=recent_bookings,
        upcoming_schedules=upcoming_schedules
    )


@theater_bp.route('/admin/theaters', methods=['GET', 'POST'])
@login_required
def admin_theaters():
    if not is_theater_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('theater.index'))

    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)

    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        location = request.form.get('location', '').strip()
        contact_number = request.form.get('contact_number', '').strip()
        description = request.form.get('description', '').strip()
        status = request.form.get('status', 'Active')

        if not name:
            flash('Theater name is required.', 'warning')
        else:
            theater = Theater(
                name=name,
                location=location,
                contact_number=contact_number,
                description=description,
                status=status,
                tenant_id=tenant_id
            )
            db.session.add(theater)
            db.session.commit()
            log_activity(current_user.id, f"Created Theater: {name}")
            flash('Theater created successfully.', 'success')
            return redirect(url_for('theater.admin_theaters'))

    theaters = Theater.query.order_by(Theater.created_at.desc()).all()
    return render_template('theater/admin/theaters.html', theaters=theaters)


@theater_bp.route('/admin/theaters/<int:theater_id>/edit', methods=['POST'])
@login_required
def edit_theater(theater_id):
    if not is_theater_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('theater.index'))

    theater = Theater.query.get_or_404(theater_id)
    theater.name = request.form.get('name', theater.name).strip()
    theater.location = request.form.get('location', theater.location).strip()
    theater.contact_number = request.form.get('contact_number', theater.contact_number).strip()
    theater.description = request.form.get('description', theater.description).strip()
    theater.status = request.form.get('status', theater.status)

    db.session.commit()
    log_activity(current_user.id, f"Updated Theater: {theater.name}")
    flash('Theater updated successfully.', 'success')
    return redirect(url_for('theater.admin_theaters'))


@theater_bp.route('/admin/theaters/delete/<int:theater_id>', methods=['POST'])
@login_required
def delete_theater(theater_id):
    if not is_theater_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('theater.index'))

    theater = Theater.query.get_or_404(theater_id)
    name = theater.name
    screens = TheaterScreen.query.filter_by(theater_id=theater.id).all()
    for sc in screens:
        ScreenSeat.query.filter_by(screen_id=sc.id).delete()
        db.session.delete(sc)
    db.session.delete(theater)
    db.session.commit()
    log_activity(current_user.id, f"Deleted Theater: {name}")
    flash(f"Theater '{name}' deleted successfully.", "success")
    return redirect(url_for('theater.admin_theaters'))


@theater_bp.route('/admin/screens/<int:theater_id>', methods=['GET', 'POST'])
@login_required
def admin_screens(theater_id):
    if not is_theater_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('theater.index'))

    theater = Theater.query.get_or_404(theater_id)
    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)

    if request.method == 'POST':
        screen_name = request.form.get('screen_name', '').strip()
        screen_number = int(request.form.get('screen_number', 1))
        row_count = int(request.form.get('row_count', 8))
        column_count = int(request.form.get('column_count', 10))
        screen_type = request.form.get('screen_type', '2D')
        status = request.form.get('status', 'Active')

        screen = TheaterScreen(
            theater_id=theater.id,
            screen_name=screen_name,
            screen_number=screen_number,
            row_count=row_count,
            column_count=column_count,
            screen_type=screen_type,
            status=status,
            tenant_id=tenant_id
        )
        db.session.add(screen)
        db.session.commit()

        # Update total screens count on theater
        theater.total_screens = TheaterScreen.query.filter_by(theater_id=theater.id).count()
        db.session.commit()

        log_activity(current_user.id, f"Created Screen: {screen_name} for Theater: {theater.name}")
        flash(f'Screen {screen_name} created successfully. Now configure seat layout grid.', 'success')
        return redirect(url_for('theater.seat_builder', screen_id=screen.id))

    screens = TheaterScreen.query.filter_by(theater_id=theater.id).all()
    return render_template('theater/admin/screens.html', theater=theater, screens=screens)


@theater_bp.route('/admin/screens/edit/<int:screen_id>', methods=['POST'])
@login_required
def edit_screen(screen_id):
    if not is_theater_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('theater.index'))

    screen = TheaterScreen.query.get_or_404(screen_id)
    screen.screen_name = request.form.get('screen_name', screen.screen_name).strip()
    screen.screen_number = int(request.form.get('screen_number', screen.screen_number))
    screen.row_count = int(request.form.get('row_count', screen.row_count))
    screen.column_count = int(request.form.get('column_count', screen.column_count))
    screen.screen_type = request.form.get('screen_type', screen.screen_type)
    screen.status = request.form.get('status', screen.status)

    db.session.commit()
    log_activity(current_user.id, f"Updated Screen: {screen.screen_name}")
    flash(f"Screen '{screen.screen_name}' updated successfully.", "success")
    return redirect(url_for('theater.admin_screens', theater_id=screen.theater_id))


@theater_bp.route('/admin/screens/delete/<int:screen_id>', methods=['POST'])
@login_required
def delete_screen(screen_id):
    if not is_theater_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('theater.index'))

    screen = TheaterScreen.query.get_or_404(screen_id)
    theater_id = screen.theater_id
    name = screen.screen_name
    ScreenSeat.query.filter_by(screen_id=screen.id).delete()
    db.session.delete(screen)

    theater = Theater.query.get(theater_id)
    if theater:
        theater.total_screens = TheaterScreen.query.filter_by(theater_id=theater.id).count()

    db.session.commit()
    log_activity(current_user.id, f"Deleted Screen: {name}")
    flash(f"Screen '{name}' deleted successfully.", "success")
    return redirect(url_for('theater.admin_screens', theater_id=theater_id))


def ensure_default_categories(tenant_id):
    categories = SeatCategory.query.filter_by(status='Active').order_by(SeatCategory.display_order.asc()).all()
    if not categories:
        defaults = [
            SeatCategory(name='Regular', color_code='#0d6efd', default_price=150.0, display_order=1, tenant_id=tenant_id),
            SeatCategory(name='Executive', color_code='#6f42c1', default_price=250.0, display_order=2, tenant_id=tenant_id),
            SeatCategory(name='Premium', color_code='#d63384', default_price=350.0, display_order=3, tenant_id=tenant_id),
            SeatCategory(name='Recliner', color_code='#fd7e14', default_price=500.0, display_order=4, tenant_id=tenant_id),
            SeatCategory(name='VIP', color_code='#ffc107', default_price=750.0, display_order=5, tenant_id=tenant_id),
        ]
        for c in defaults:
            db.session.add(c)
        db.session.commit()
        categories = SeatCategory.query.filter_by(status='Active').order_by(SeatCategory.display_order.asc()).all()
    return categories


@theater_bp.route('/admin/seat-builder/<int:screen_id>', methods=['GET', 'POST'])
@login_required
def seat_builder(screen_id):
    if not is_theater_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('theater.index'))

    screen = TheaterScreen.query.get_or_404(screen_id)
    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)
    categories = ensure_default_categories(tenant_id)

    if request.method == 'POST':
        # Batch save generated seat grid layout
        seat_matrix_data = request.form.get('seat_matrix_data')
        if seat_matrix_data:
            try:
                matrix = json.loads(seat_matrix_data)
                # Clear existing seats for screen
                ScreenSeat.query.filter_by(screen_id=screen.id).delete()

                seat_objects = []
                total_valid_seats = 0
                for item in matrix:
                    seat_num = item.get('seat_number')
                    row_lbl = item.get('row_label')
                    col_num = int(item.get('col_number'))
                    cat_id = item.get('category_id')
                    is_blocked = item.get('is_blocked', False)
                    is_accessible = item.get('is_accessible', False)

                    seat_obj = ScreenSeat(
                        screen_id=screen.id,
                        seat_number=seat_num,
                        row_label=row_lbl,
                        col_number=col_num,
                        category_id=int(cat_id) if cat_id else None,
                        is_blocked=is_blocked,
                        is_accessible=is_accessible,
                        tenant_id=tenant_id
                    )
                    seat_objects.append(seat_obj)
                    if not is_blocked:
                        total_valid_seats += 1

                db.session.bulk_save_objects(seat_objects)
                screen.total_seats = total_valid_seats
                db.session.commit()

                log_activity(current_user.id, f"Configured Seat Layout for Screen {screen.screen_name} Total Seats: {total_valid_seats}")
                flash(f"Seat matrix layout saved successfully! Total capacity: {total_valid_seats} seats.", "success")
                return redirect(url_for('theater.admin_screens', theater_id=screen.theater_id))
            except Exception as e:
                db.session.rollback()
                flash(f"Error saving seat layout: {e}", "danger")

    existing_seats = ScreenSeat.query.filter_by(screen_id=screen.id).all()
    existing_seats_json = [
        {
            'id': s.id,
            'seat_number': s.seat_number,
            'row_label': s.row_label,
            'col_number': s.col_number,
            'category_id': s.category_id,
            'is_blocked': s.is_blocked,
            'is_accessible': s.is_accessible
        }
        for s in existing_seats
    ]

    categories_json = [
        {
            'id': c.id,
            'name': c.name,
            'color_code': c.color_code,
            'default_price': float(c.default_price)
        }
        for c in categories
    ]

    return render_template(
        'theater/admin/seat_builder.html',
        screen=screen,
        categories=categories,
        categories_json=categories_json,
        existing_seats=existing_seats,
        existing_seats_json=existing_seats_json
    )


@theater_bp.route('/admin/movies', methods=['GET', 'POST'])
@login_required
def admin_movies():
    if not is_theater_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('theater.index'))

    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)

    if request.method == 'POST':
        title = request.form.get('title', '').strip()
        description = request.form.get('description', '').strip()
        genre = request.form.get('genre', 'Action')
        duration_mins = int(request.form.get('duration_mins', 120))
        language = request.form.get('language', 'Hindi')
        rating = request.form.get('rating', 'U/A 13+')
        poster_url = request.form.get('poster_url', '').strip()
        banner_url = request.form.get('banner_url', '').strip()
        trailer_url = request.form.get('trailer_url', '').strip()
        status = request.form.get('status', 'Now Showing')

        movie = MovieShow(
            title=title,
            description=description,
            genre=genre,
            duration_mins=duration_mins,
            language=language,
            rating=rating,
            poster_url=poster_url or 'https://images.unsplash.com/photo-1489599849927-2ee91cede3ba?w=500&q=80',
            banner_url=banner_url,
            trailer_url=trailer_url,
            status=status,
            tenant_id=tenant_id
        )
        db.session.add(movie)
        db.session.commit()
        log_activity(current_user.id, f"Added Movie: {title}")
        flash(f"Movie '{title}' added to catalogue successfully.", "success")
        return redirect(url_for('theater.admin_movies'))

    query = MovieShow.query
    if tenant_id:
        query = query.filter_by(tenant_id=tenant_id)
    movies = query.order_by(MovieShow.created_at.desc()).all()
    return render_template('theater/admin/movies.html', movies=movies)


@theater_bp.route('/admin/movies/edit/<int:movie_id>', methods=['POST'])
@login_required
def edit_movie(movie_id):
    if not is_theater_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('theater.index'))

    movie = MovieShow.query.get_or_404(movie_id)
    movie.title = request.form.get('title', movie.title).strip()
    movie.description = request.form.get('description', movie.description).strip()
    movie.genre = request.form.get('genre', movie.genre)
    try:
        movie.duration_mins = int(request.form.get('duration_mins', movie.duration_mins))
    except ValueError:
        pass
    movie.language = request.form.get('language', movie.language)
    movie.rating = request.form.get('rating', movie.rating)
    movie.poster_url = request.form.get('poster_url', movie.poster_url).strip()
    movie.banner_url = request.form.get('banner_url', movie.banner_url).strip()
    movie.trailer_url = request.form.get('trailer_url', movie.trailer_url).strip()
    movie.status = request.form.get('status', movie.status)

    db.session.commit()
    log_activity(current_user.id, f"Updated Movie: {movie.title}")
    flash(f"Movie '{movie.title}' updated successfully.", "success")
    return redirect(url_for('theater.admin_movies'))


@theater_bp.route('/admin/movies/delete/<int:movie_id>', methods=['POST'])
@login_required
def delete_movie(movie_id):
    if not is_theater_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('theater.index'))

    movie = MovieShow.query.get_or_404(movie_id)
    title = movie.title
    db.session.delete(movie)
    db.session.commit()
    log_activity(current_user.id, f"Deleted Movie: {title}")
    flash(f"Movie '{title}' deleted successfully.", "success")
    return redirect(url_for('theater.admin_movies'))


@theater_bp.route('/admin/schedules', methods=['GET', 'POST'])
@login_required
def admin_schedules():
    if not is_theater_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('theater.index'))

    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)

    if request.method == 'POST':
        try:
            movie_id = int(request.form.get('movie_id', 0))
            theater_id = int(request.form.get('theater_id', 0))
            screen_id = int(request.form.get('screen_id', 0))
            show_date_str = (request.form.get('show_date') or '').strip()
            end_date_str = (request.form.get('end_date') or show_date_str).strip() or show_date_str
            start_time_str = (request.form.get('start_time') or '').strip()
            try:
                base_modifier = float(request.form.get('base_price_modifier', 0) or 0)
            except ValueError:
                base_modifier = 0.0

            if not movie_id or not theater_id or not screen_id or not show_date_str or not start_time_str:
                flash("Please fill in all mandatory fields.", "warning")
                return redirect(url_for('theater.admin_schedules'))

            try:
                show_date_val = datetime.strptime(show_date_str, '%Y-%m-%d').date()
            except ValueError:
                flash("Invalid show start date format.", "warning")
                return redirect(url_for('theater.admin_schedules'))

            try:
                end_date_val = datetime.strptime(end_date_str, '%Y-%m-%d').date() if end_date_str else show_date_val
            except ValueError:
                flash("Invalid show end date format.", "warning")
                return redirect(url_for('theater.admin_schedules'))

            if end_date_val < show_date_val:
                flash("Show end date cannot be earlier than the start date.", "warning")
                return redirect(url_for('theater.admin_schedules'))

            if len(start_time_str.split(':')) == 3:
                start_time_val = datetime.strptime(start_time_str, '%H:%M:%S').time()
            else:
                start_time_val = datetime.strptime(start_time_str, '%H:%M').time()

            movie = MovieShow.query.get(movie_id)
            # End time calculation
            start_dt = datetime.combine(show_date_val, start_time_val)
            end_dt = start_dt + timedelta(minutes=movie.duration_mins + 20 if movie else 120)
            end_time_val = end_dt.time()

            schedule = ShowSchedule(
                movie_id=movie_id,
                theater_id=theater_id,
                screen_id=screen_id,
                show_date=show_date_val,
                end_date=end_date_val,
                start_time=start_time_val,
                end_time=end_time_val,
                base_price_modifier=base_modifier,
                status='Scheduled',
                tenant_id=tenant_id
            )
            db.session.add(schedule)
            db.session.flush()

            # Add seat pricing overrides
            categories = SeatCategory.query.filter_by(status='Active').all()
            for cat in categories:
                cat_price_key = f"price_cat_{cat.id}"
                cat_price = float(request.form.get(cat_price_key, cat.default_price))
                pricing = ShowSeatPricing(
                    schedule_id=schedule.id,
                    category_id=cat.id,
                    price=cat_price + base_modifier,
                    tenant_id=tenant_id
                )
                db.session.add(pricing)

            db.session.commit()
            log_activity(current_user.id, f"Published Schedule for {movie.title if movie else 'Movie'} on {show_date_str}")
            flash('Show schedule published successfully.', 'success')
        except Exception as e:
            db.session.rollback()
            flash(f"Error publishing show schedule: {str(e)}", "danger")

        return redirect(url_for('theater.admin_schedules'))

    try:
        mv_q = MovieShow.query.filter(MovieShow.status.in_(['Now Showing', 'Upcoming']))
        th_q = Theater.query.filter_by(status='Active')
        sc_q = TheaterScreen.query.filter_by(status='Active')
        sch_q = ShowSchedule.query
        if tenant_id:
            mv_q = mv_q.filter_by(tenant_id=tenant_id)
            th_q = th_q.filter_by(tenant_id=tenant_id)
            sc_q = sc_q.filter_by(tenant_id=tenant_id)
            sch_q = sch_q.filter_by(tenant_id=tenant_id)

        movies = mv_q.all()
        theaters = th_q.all()
        screens = sc_q.all()
        categories = ensure_default_categories(tenant_id)
        schedules = sch_q.order_by(ShowSchedule.show_date.desc(), ShowSchedule.start_time.asc()).all()
    except Exception as e:
        movies = []
        theaters = []
        screens = []
        categories = []
        schedules = []

    return render_template(
        'theater/admin/schedules.html',
        movies=movies,
        theaters=theaters,
        screens=screens,
        categories=categories,
        schedules=schedules,
        today_date=date.today().strftime('%Y-%m-%d')
    )


@theater_bp.route('/admin/schedules/edit/<int:schedule_id>', methods=['POST'])
@login_required
def edit_schedule(schedule_id):
    if not is_theater_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('theater.index'))

    schedule = ShowSchedule.query.get_or_404(schedule_id)
    try:
        movie_id = int(request.form.get('movie_id'))
        theater_id = int(request.form.get('theater_id'))
        screen_id = int(request.form.get('screen_id'))
        show_date_str = (request.form.get('show_date') or '').strip()
        end_date_str = (request.form.get('end_date') or show_date_str).strip() or show_date_str
        start_time_str = (request.form.get('start_time') or '').strip()
        status = request.form.get('status', 'Scheduled')
        base_price = request.form.get('base_price_modifier', request.form.get('base_price'))

        if not show_date_str or not start_time_str:
            flash('Please fill in all mandatory fields.', 'warning')
            return redirect(url_for('theater.admin_schedules'))

        movie = MovieShow.query.get(movie_id)
        try:
            show_date_obj = datetime.strptime(show_date_str, '%Y-%m-%d').date()
        except ValueError:
            flash('Invalid show start date format.', 'warning')
            return redirect(url_for('theater.admin_schedules'))

        try:
            end_date_obj = datetime.strptime(end_date_str, '%Y-%m-%d').date() if end_date_str else show_date_obj
        except ValueError:
            flash('Invalid show end date format.', 'warning')
            return redirect(url_for('theater.admin_schedules'))

        if end_date_obj < show_date_obj:
            flash('Show end date cannot be earlier than the start date.', 'warning')
            return redirect(url_for('theater.admin_schedules'))

        if len(start_time_str.split(':')) == 3:
            start_time_obj = datetime.strptime(start_time_str, '%H:%M:%S').time()
        else:
            start_time_obj = datetime.strptime(start_time_str, '%H:%M').time()

        end_dt = datetime.combine(show_date_obj, start_time_obj) + timedelta(minutes=movie.duration_mins if movie else 120)
        end_time_obj = end_dt.time()

        schedule.movie_id = movie_id
        schedule.theater_id = theater_id
        schedule.screen_id = screen_id
        schedule.show_date = show_date_obj
        schedule.end_date = end_date_obj
        schedule.start_time = start_time_obj
        schedule.end_time = end_time_obj
        schedule.status = status
        if base_price is not None and str(base_price).strip() != '':
            try:
                schedule.base_price_modifier = float(base_price)
            except ValueError:
                pass

        db.session.commit()
        log_activity(current_user.id, f"Updated Show Schedule #{schedule.id} for {movie.title if movie else 'Movie'}")
        flash("Show schedule updated successfully.", "success")
    except Exception as e:
        db.session.rollback()
        flash(f"Error updating show schedule: {str(e)}", "danger")

    return redirect(url_for('theater.admin_schedules'))


@theater_bp.route('/admin/schedules/delete/<int:schedule_id>', methods=['POST'])
@login_required
def delete_schedule(schedule_id):
    if not is_theater_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('theater.index'))

    schedule = ShowSchedule.query.get_or_404(schedule_id)
    movie_title = schedule.movie.title if schedule.movie else "Show"
    
    # Remove associated pricings and locks
    ShowSeatPricing.query.filter_by(schedule_id=schedule.id).delete()
    SeatLock.query.filter_by(schedule_id=schedule.id).delete()
    
    db.session.delete(schedule)
    db.session.commit()
    log_activity(current_user.id, f"Deleted Show Schedule for {movie_title}")
    flash(f"Show schedule for '{movie_title}' deleted successfully.", "success")
    return redirect(url_for('theater.admin_schedules'))


@theater_bp.route('/admin/bookings')
@login_required
def admin_bookings():
    if not is_theater_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('theater.index'))

    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)
    try:
        query = TheaterBooking.query
        if tenant_id:
            query = query.filter_by(tenant_id=tenant_id)
        bookings = query.order_by(TheaterBooking.created_at.desc()).all()
    except Exception as e:
        import traceback
        current_app.logger.error(f"Error loading admin bookings: {e}\n{traceback.format_exc()}")
        db.session.rollback()
        bookings = []
        flash(f'Error loading bookings data: {e}', 'danger')

    return render_template('theater/admin/bookings.html', bookings=bookings)


@theater_bp.route('/admin/settings', methods=['GET', 'POST'])
@login_required
def admin_settings():
    if not is_theater_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('theater.index'))

    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)

    if request.method == 'POST':
        setting_keys = [
            'convenience_fee_percent', 'tax_percent', 'seat_lock_duration_mins',
            'cancellation_allowed_hours_before', 'cancellation_fee_percent',
            'ticket_terms'
        ]
        for k in setting_keys:
            val = request.form.get(k, '').strip()
            setting = TheaterSetting.query.filter_by(key=k).first()
            if not setting:
                setting = TheaterSetting(key=k, value=val, tenant_id=tenant_id)
                db.session.add(setting)
            else:
                setting.value = val

        db.session.commit()
        log_activity(current_user.id, "Updated Theater Booking Module Settings")
        flash('Theater settings saved successfully.', 'success')
        return redirect(url_for('theater.admin_settings'))

    settings_objs = TheaterSetting.query.all()
    settings = {s.key: s.value for s in settings_objs}

    # Seat Categories Management
    categories = ensure_default_categories(tenant_id)

    return render_template('theater/admin/settings.html', settings=settings, categories=categories)


@theater_bp.route('/admin/seat-categories', methods=['POST'])
@login_required
def save_seat_category():
    if not is_theater_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('theater.index'))

    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)
    cat_id = request.form.get('category_id')
    name = request.form.get('name', '').strip()
    color_code = request.form.get('color_code', '#0d6efd')
    default_price = float(request.form.get('default_price', 150.0))

    if cat_id:
        cat = SeatCategory.query.get(int(cat_id))
        if cat:
            cat.name = name
            cat.color_code = color_code
            cat.default_price = default_price
    else:
        cat = SeatCategory(
            name=name,
            color_code=color_code,
            default_price=default_price,
            tenant_id=tenant_id
        )
        db.session.add(cat)

    db.session.commit()
    flash(f"Seat category '{name}' saved.", "success")
    return redirect(url_for('theater.admin_settings'))


@theater_bp.route('/admin/seat-categories/delete/<int:category_id>', methods=['POST'])
@login_required
def delete_seat_category(category_id):
    if not is_theater_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('theater.index'))

    cat = SeatCategory.query.get_or_404(category_id)
    name = cat.name
    db.session.delete(cat)
    db.session.commit()
    log_activity(current_user.id, f"Deleted Seat Category: {name}")
    flash(f"Seat category '{name}' deleted successfully.", "success")
    return redirect(url_for('theater.admin_settings'))



# ------------------------------------------------------------------------------
# RESIDENT BOOKING FLOW ROUTES
# ------------------------------------------------------------------------------

@theater_bp.route('/')
@login_required
def index():
    now_showing = MovieShow.query.filter_by(status='Now Showing').all()
    upcoming = MovieShow.query.filter_by(status='Upcoming').all()
    theaters = Theater.query.filter_by(status='Active').all()

    return render_template(
        'theater/resident/index.html',
        now_showing=now_showing,
        upcoming=upcoming,
        theaters=theaters
    )


@theater_bp.route('/movie/<int:movie_id>')
@login_required
def movie_details(movie_id):
    movie = MovieShow.query.get_or_404(movie_id)
    selected_date_str = request.args.get('date', date.today().strftime('%Y-%m-%d'))
    try:
        selected_date = datetime.strptime(selected_date_str, '%Y-%m-%d').date()
    except Exception:
        selected_date = date.today()

    from sqlalchemy import or_, and_
    schedules = ShowSchedule.query.filter(
        ShowSchedule.movie_id == movie.id,
        ShowSchedule.status != 'Cancelled',
        or_(
            ShowSchedule.show_date == selected_date,
            and_(
                ShowSchedule.show_date <= selected_date,
                ShowSchedule.end_date.is_not(None),
                ShowSchedule.end_date >= selected_date
            )
        )
    ).order_by(ShowSchedule.start_time.asc()).all()

    # Next 7 dates for date selector bar
    date_list = [date.today() + timedelta(days=i) for i in range(7)]

    return render_template(
        'theater/resident/movie_details.html',
        movie=movie,
        selected_date=selected_date,
        date_list=date_list,
        schedules=schedules
    )


@theater_bp.route('/show/<int:schedule_id>/seats')
@login_required
def seat_selection(schedule_id):
    schedule = ShowSchedule.query.get_or_404(schedule_id)
    screen = schedule.screen
    theater = schedule.theater
    movie = schedule.movie

    # Release any expired seat locks before rendering layout
    SeatLock.query.filter(SeatLock.expires_at < datetime.now(UTC).replace(tzinfo=None)).delete()
    db.session.commit()

    # Fetch physical seats
    all_seats = ScreenSeat.query.filter_by(screen_id=screen.id).all()
    
    # Active locks for this schedule
    active_locks = SeatLock.query.filter_by(schedule_id=schedule.id, status='Active').all()
    locked_seat_ids = {l.seat_id: l.user_id for l in active_locks}

    # Booked seats for confirmed bookings
    confirmed_bookings = TheaterBooking.query.filter_by(schedule_id=schedule.id, booking_status='Confirmed').all()
    booked_seat_ids = set()
    for b in confirmed_bookings:
        for item in b.items:
            booked_seat_ids.add(item.seat_id)

    # Schedule category prices
    pricings = ShowSeatPricing.query.filter_by(schedule_id=schedule.id).all()
    pricing_map = {p.category_id: p.price for p in pricings}

    categories = SeatCategory.query.filter_by(status='Active').order_by(SeatCategory.display_order.asc()).all()

    return render_template(
        'theater/resident/seat_selection.html',
        schedule=schedule,
        screen=screen,
        theater=theater,
        movie=movie,
        all_seats=all_seats,
        locked_seat_ids=locked_seat_ids,
        booked_seat_ids=booked_seat_ids,
        pricing_map=pricing_map,
        categories=categories
    )


# ------------------------------------------------------------------------------
# ATOMIC SEAT LOCKING API (ANTI-DOUBLE-BOOKING)
# ------------------------------------------------------------------------------

@theater_bp.route('/api/lock-seats', methods=['POST'])
@login_required
def api_lock_seats():
    data = request.get_json() or request.form
    schedule_id = int(data.get('schedule_id', 0))
    seat_ids = data.get('seat_ids', [])

    if isinstance(seat_ids, str):
        try:
            seat_ids = json.loads(seat_ids)
        except Exception:
            seat_ids = [int(s) for s in seat_ids.split(',') if s.strip().isdigit()]

    if not schedule_id or not seat_ids:
        return jsonify({'success': False, 'message': 'Please select at least one seat.'}), 400

    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)
    lock_duration_setting = TheaterSetting.query.filter_by(key='seat_lock_duration_mins').first()
    lock_mins = int(lock_duration_setting.value) if lock_duration_setting and lock_duration_setting.value.isdigit() else 10

    # ATOMIC DATABASE LOCK CHECK WITH FOR UPDATE
    with db.session.begin_nested():
        # Clear stale locks first
        SeatLock.query.filter(SeatLock.expires_at < datetime.now(UTC).replace(tzinfo=None)).delete()

        # Check existing locks for these seats on this schedule
        existing_lock = SeatLock.query.filter(
            SeatLock.schedule_id == schedule_id,
            SeatLock.seat_id.in_(seat_ids),
            SeatLock.status == 'Active'
        ).with_for_update().first()

        if existing_lock and existing_lock.user_id != current_user.id:
            return jsonify({'success': False, 'message': 'One or more selected seats were just locked by another user. Please choose different seats.'}), 409

        # Check existing confirmed bookings for these seats
        booked_item = TheaterBookingItem.query.join(TheaterBooking).filter(
            TheaterBooking.schedule_id == schedule_id,
            TheaterBooking.booking_status == 'Confirmed',
            TheaterBookingItem.seat_id.in_(seat_ids)
        ).first()

        if booked_item:
            return jsonify({'success': False, 'message': f'Seat {booked_item.seat_number} has already been sold.'}), 409

        # Generate lock token and create lock records
        lock_token = f"LOCK-{uuid.uuid4().hex[:12].upper()}"
        expires_at = datetime.now(UTC).replace(tzinfo=None) + timedelta(minutes=lock_mins)

        # Clear any prior lock held by this user for this schedule
        SeatLock.query.filter_by(schedule_id=schedule_id, user_id=current_user.id).delete()

        for s_id in seat_ids:
            seat_lock = SeatLock(
                schedule_id=schedule_id,
                seat_id=s_id,
                user_id=current_user.id,
                resident_id=current_user.resident.id if hasattr(current_user, 'resident') and current_user.resident else None,
                lock_token=lock_token,
                expires_at=expires_at,
                status='Active',
                tenant_id=tenant_id
            )
            db.session.add(seat_lock)

    db.session.commit()

    return jsonify({
        'success': True,
        'lock_token': lock_token,
        'expires_at': expires_at.isoformat(),
        'lock_duration_seconds': lock_mins * 60,
        'redirect_url': url_for('theater.checkout', lock_token=lock_token)
    })


@theater_bp.route('/checkout/<lock_token>')
@login_required
def checkout(lock_token):
    try:
        locks = SeatLock.query.filter_by(lock_token=lock_token, user_id=current_user.id, status='Active').all()
    except Exception as e:
        import traceback
        current_app.logger.error(f"Error querying seat locks: {e}\n{traceback.format_exc()}")
        db.session.rollback()
        flash(f'Error loading checkout: {e}', 'danger')
        return redirect(url_for('theater.index'))

    if not locks or locks[0].expires_at < datetime.now(UTC).replace(tzinfo=None):
        flash('Your seat reservation lock has expired. Please select your seats again.', 'warning')
        return redirect(url_for('theater.index'))

    schedule = locks[0].schedule
    seats = [l.seat for l in locks]

    # Calculate pricing
    pricings = ShowSeatPricing.query.filter_by(schedule_id=schedule.id).all()
    pricing_map = {p.category_id: p.price for p in pricings}

    base_amount = 0.0
    seat_breakdown = []
    for s in seats:
        cat_name = s.category.name if s.category else 'Regular'
        cat_price = float(pricing_map.get(s.category_id, s.category.default_price if s.category else 150.0))
        base_amount += cat_price
        seat_breakdown.append({
            'seat_id': s.id,
            'seat_number': s.seat_number,
            'category_name': cat_name,
            'price': cat_price
        })

    tax_setting = TheaterSetting.query.filter_by(key='tax_percent').first()
    tax_pct = float(tax_setting.value) if tax_setting and tax_setting.value else 18.0
    taxes_amount = round(base_amount * (tax_pct / 100.0), 2)

    fee_setting = TheaterSetting.query.filter_by(key='convenience_fee_percent').first()
    fee_pct = float(fee_setting.value) if fee_setting and fee_setting.value else 5.0
    convenience_fee = round(base_amount * (fee_pct / 100.0), 2)

    total_amount = round(base_amount + taxes_amount + convenience_fee, 2)

    time_remaining_seconds = int((locks[0].expires_at - datetime.now(UTC).replace(tzinfo=None)).total_seconds())

    try:
        from app.routes.payments import get_active_payment_methods
        payment_methods = get_active_payment_methods()
    except Exception as e:
        import traceback
        current_app.logger.error(f"Error loading payment methods: {e}\n{traceback.format_exc()}")
        db.session.rollback()
        payment_methods = [
            {'id': 'UPI', 'label': 'UPI Payment', 'sub': 'Google Pay, PhonePe, Paytm', 'icon': 'fa-solid fa-qrcode text-success', 'badge': 'Instant'},
            {'id': 'Cards', 'label': 'Credit & Debit Cards', 'sub': 'Visa, MasterCard, RuPay', 'icon': 'fa-solid fa-credit-card text-primary', 'badge': 'Popular'},
        ]

    return render_template(
        'theater/resident/checkout.html',
        lock_token=lock_token,
        schedule=schedule,
        movie=schedule.movie,
        theater=schedule.theater,
        screen=schedule.screen,
        seats=seats,
        seat_breakdown=seat_breakdown,
        base_amount=base_amount,
        taxes_amount=taxes_amount,
        convenience_fee=convenience_fee,
        total_amount=total_amount,
        payment_methods=payment_methods,
        time_remaining_seconds=max(0, time_remaining_seconds)
    )


@theater_bp.route('/api/process-payment', methods=['POST'])
@login_required
def api_process_payment():
    data = request.get_json() or request.form
    lock_token = data.get('lock_token')
    payment_method = data.get('payment_method', 'UPI')

    locks = SeatLock.query.filter_by(lock_token=lock_token, user_id=current_user.id, status='Active').all()
    if not locks or locks[0].expires_at < datetime.now(UTC).replace(tzinfo=None):
        return jsonify({'success': False, 'message': 'Seat lock expired. Please pick your seats again.'}), 400

    schedule = locks[0].schedule
    seats = [l.seat for l in locks]
    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)

    # Compute breakdown
    pricings = ShowSeatPricing.query.filter_by(schedule_id=schedule.id).all()
    pricing_map = {p.category_id: p.price for p in pricings}

    base_amount = 0.0
    items_to_create = []
    for s in seats:
        cat_name = s.category.name if s.category else 'Regular'
        cat_price = float(pricing_map.get(s.category_id, s.category.default_price if s.category else 150.0))
        base_amount += cat_price
        items_to_create.append({
            'seat_id': s.id,
            'seat_number': s.seat_number,
            'category_name': cat_name,
            'price': cat_price
        })

    tax_setting = TheaterSetting.query.filter_by(key='tax_percent').first()
    tax_pct = float(tax_setting.value) if tax_setting and tax_setting.value else 18.0
    taxes_amount = round(base_amount * (tax_pct / 100.0), 2)

    fee_setting = TheaterSetting.query.filter_by(key='convenience_fee_percent').first()
    fee_pct = float(fee_setting.value) if fee_setting and fee_setting.value else 5.0
    convenience_fee = round(base_amount * (fee_pct / 100.0), 2)

    total_amount = round(base_amount + taxes_amount + convenience_fee, 2)

    # Create Payment Transaction via Universal Payment Gateway model
    txn_ref = f"TXN-TKT-{uuid.uuid4().hex[:8].upper()}"
    payment_txn = PaymentTransaction(
        transaction_ref=txn_ref,
        module_name='Theater Booking',
        reference_id='PENDING',
        gateway_name='Universal_Gateway',
        gateway_order_id=f"ORD-{uuid.uuid4().hex[:10].upper()}",
        gateway_payment_id=f"PAY-{uuid.uuid4().hex[:10].upper()}",
        amount=total_amount,
        tax_amount=taxes_amount,
        convenience_fee=convenience_fee,
        payment_method=payment_method,
        status='Paid',
        paid_at=datetime.now(UTC).replace(tzinfo=None),
        user_id=current_user.id,
        resident_id=current_user.resident.id if hasattr(current_user, 'resident') and current_user.resident else None,
        tenant_id=tenant_id
    )
    db.session.add(payment_txn)
    db.session.flush()

    # Generate Booking Reference and QR token
    booking_ref = f"TKT-{datetime.now(UTC).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
    qr_token = f"QR-THEATER-{uuid.uuid4().hex[:16].upper()}"

    booking = TheaterBooking(
        booking_reference=booking_ref,
        schedule_id=schedule.id,
        resident_id=current_user.resident.id if hasattr(current_user, 'resident') and current_user.resident else None,
        user_id=current_user.id,
        payment_transaction_id=payment_txn.id,
        total_seats_count=len(seats),
        base_amount=base_amount,
        taxes_amount=taxes_amount,
        convenience_fee=convenience_fee,
        total_amount=total_amount,
        payment_status='Paid',
        booking_status='Confirmed',
        qr_code_token=qr_token,
        tenant_id=tenant_id
    )
    db.session.add(booking)
    db.session.flush()

    payment_txn.reference_id = str(booking.id)

    # Create booking items
    for item in items_to_create:
        b_item = TheaterBookingItem(
            booking_id=booking.id,
            seat_id=item['seat_id'],
            seat_number=item['seat_number'],
            category_name=item['category_name'],
            price=item['price'],
            tenant_id=tenant_id
        )
        db.session.add(b_item)

    # Convert seat locks
    for l in locks:
        l.status = 'Converted'

    db.session.commit()

    log_activity(current_user.id, f"Booked Movie Tickets: {booking_ref} Seats: {[s.seat_number for s in seats]}")

    return jsonify({
        'success': True,
        'booking_reference': booking_ref,
        'redirect_url': url_for('theater.view_ticket', booking_ref=booking_ref)
    })


@theater_bp.route('/ticket/<booking_ref>')
@login_required
def view_ticket(booking_ref):
    booking = TheaterBooking.query.filter_by(booking_reference=booking_ref).first_or_404()
    if booking.user_id != current_user.id and not is_theater_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('theater.index'))

    schedule = booking.schedule
    screen = schedule.screen
    theater = schedule.theater
    movie = schedule.movie

    return render_template(
        'theater/resident/ticket.html',
        booking=booking,
        schedule=schedule,
        screen=screen,
        theater=theater,
        movie=movie
    )


@theater_bp.route('/my-tickets')
@login_required
def my_tickets():
    bookings = TheaterBooking.query.filter_by(user_id=current_user.id).order_by(TheaterBooking.created_at.desc()).all()
    return render_template('theater/resident/my_tickets.html', bookings=bookings)


@theater_bp.route('/api/cancel-booking/<int:booking_id>', methods=['POST'])
@login_required
def cancel_booking(booking_id):
    booking = TheaterBooking.query.get_or_404(booking_id)

    if booking.user_id != current_user.id and not is_theater_admin():
        return jsonify({'success': False, 'message': 'Unauthorized.'}), 403

    if booking.booking_status == 'Cancelled':
        return jsonify({'success': False, 'message': 'Booking is already cancelled.'}), 400

    # Rules check
    hours_setting = TheaterSetting.query.filter_by(key='cancellation_allowed_hours_before').first()
    allowed_hours = float(hours_setting.value) if hours_setting and hours_setting.value else 2.0

    show_dt = datetime.combine(booking.schedule.show_date, booking.schedule.start_time)
    hours_left = (show_dt - datetime.now(UTC).replace(tzinfo=None)).total_seconds() / 3600.0

    if hours_left < allowed_hours and not is_theater_admin():
        return jsonify({'success': False, 'message': f'Cancellations are only allowed up to {allowed_hours} hours prior to showtime.'}), 400

    fee_setting = TheaterSetting.query.filter_by(key='cancellation_fee_percent').first()
    fee_pct = float(fee_setting.value) if fee_setting and fee_setting.value else 20.0

    cancellation_fee = round(float(booking.total_amount) * (fee_pct / 100.0), 2)
    refund_amount = round(float(booking.total_amount) - cancellation_fee, 2)

    booking.booking_status = 'Cancelled'
    booking.cancellation_reason = request.form.get('reason', 'Cancelled by user')
    booking.cancelled_at = datetime.now(UTC).replace(tzinfo=None)
    booking.refund_amount = refund_amount
    booking.refund_status = 'Processed'
    booking.payment_status = 'Refunded'

    if booking.payment_transaction:
        booking.payment_transaction.refund_status = 'Processed'
        booking.payment_transaction.refund_amount = refund_amount

    db.session.commit()
    log_activity(current_user.id, f"Cancelled Ticket Booking: {booking.booking_reference}")

    return jsonify({
        'success': True,
        'message': f"Booking cancelled successfully. Refund of ₹{refund_amount} processed after {fee_pct}% cancellation fee.",
        'refund_amount': refund_amount
    })


@theater_bp.route('/api/email-ticket/<int:booking_id>', methods=['POST'])
@login_required
def api_email_ticket(booking_id):
    booking = TheaterBooking.query.get_or_404(booking_id)

    if booking.user_id != current_user.id and not is_theater_admin():
        return jsonify({'success': False, 'message': 'Unauthorized.'}), 403

    data = request.get_json(silent=True) or request.form or {}
    recipient_email = data.get('email', '').strip()

    if not recipient_email:
        if booking.resident and booking.resident.email:
            recipient_email = booking.resident.email
        elif hasattr(current_user, 'resident') and current_user.resident and current_user.resident.email:
            recipient_email = current_user.resident.email
        elif getattr(current_user, 'email', None):
            recipient_email = current_user.email

    if not recipient_email:
        return jsonify({'success': False, 'message': 'No registered email found in your profile. Please specify an email address.'}), 400

    schedule = booking.schedule
    movie = schedule.movie
    screen = schedule.screen
    theater = schedule.theater
    seats_str = ", ".join([item.seat_number for item in booking.items])

    subject = f"Your Cinema Ticket Pass - {movie.title} ({booking.booking_reference})"
    
    html_body = f"""
    <div style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto; border: 1px solid #e2e8f0; border-radius: 12px; overflow: hidden;">
        <div style="background: linear-gradient(135deg, #0f172a, #1e1b4b); color: white; padding: 24px; text-align: center;">
            <div style="font-size: 12px; color: #fbbf24; text-transform: uppercase; font-weight: bold; letter-spacing: 1px;">Clubhouse Cinema Pass</div>
            <h2 style="margin: 8px 0 0 0; font-size: 24px; color: white;">{movie.title}</h2>
            <div style="margin-top: 8px;"><span style="background: #dc2626; color: white; padding: 4px 10px; border-radius: 12px; font-size: 12px;">{movie.rating} • {movie.language} • {movie.genre}</span></div>
        </div>
        <div style="padding: 24px; background: #ffffff;">
            <table style="width: 100%; border-collapse: collapse; margin-bottom: 20px;">
                <tr>
                    <td style="padding: 8px 0; color: #64748b; font-size: 13px;">Booking Ref:</td>
                    <td style="padding: 8px 0; font-weight: bold; color: #0f172a; text-align: right;">{booking.booking_reference}</td>
                </tr>
                <tr>
                    <td style="padding: 8px 0; color: #64748b; font-size: 13px;">Theater Venue:</td>
                    <td style="padding: 8px 0; font-weight: bold; color: #0d6efd; text-align: right;">{theater.name}</td>
                </tr>
                <tr>
                    <td style="padding: 8px 0; color: #64748b; font-size: 13px;">Screen / Format:</td>
                    <td style="padding: 8px 0; font-weight: bold; color: #0f172a; text-align: right;">{screen.screen_name} ({screen.screen_type})</td>
                </tr>
                <tr>
                    <td style="padding: 8px 0; color: #64748b; font-size: 13px;">Show Date & Time:</td>
                    <td style="padding: 8px 0; font-weight: bold; color: #0f172a; text-align: right;">{schedule.show_date.strftime('%d %b %Y (%a)')} @ {schedule.start_time.strftime('%I:%M %p')}</td>
                </tr>
                <tr>
                    <td style="padding: 8px 0; color: #64748b; font-size: 13px;">Assigned Seats ({booking.total_seats_count}):</td>
                    <td style="padding: 8px 0; font-weight: bold; color: #dc2626; font-size: 16px; text-align: right;">{seats_str}</td>
                </tr>
                <tr>
                    <td style="padding: 8px 0; color: #64748b; font-size: 13px;">Total Paid:</td>
                    <td style="padding: 8px 0; font-weight: bold; color: #16a34a; font-size: 16px; text-align: right;">₹{"%.2f" % booking.total_amount}</td>
                </tr>
            </table>

            <div style="background: #f8fafc; border: 2px dashed #cbd5e1; border-radius: 12px; padding: 20px; text-align: center; margin-top: 15px;">
                <div style="font-size: 11px; color: #64748b; text-transform: uppercase; font-weight: bold; letter-spacing: 1px; margin-bottom: 8px;">Entrance Gate QR Code Pass</div>
                <div style="margin: 10px auto;">
                    <img src="https://api.qrserver.com/v1/create-qr-code/?size=180x180&data={booking.qr_code_token}" alt="QR Gate Pass" width="180" height="180" style="display: block; margin: 0 auto; border: 4px solid #ffffff; box-shadow: 0 4px 10px rgba(0,0,0,0.12); border-radius: 8px;">
                </div>
                <div style="font-family: monospace; font-size: 13px; font-weight: bold; color: #0f172a; margin-top: 8px; letter-spacing: 0.5px;">{booking.qr_code_token}</div>
                <div style="font-size: 11px; color: #94a3b8; margin-top: 4px;">Scan this QR code image at the entrance scanner for entry verification.</div>
            </div>
        </div>
        <div style="background: #f1f5f9; padding: 12px; text-align: center; color: #64748b; font-size: 12px;">
            Enjoy your movie experience at Clubhouse Theater!
        </div>
    </div>
    """

    try:
        from app.utils.email import send_system_email
        send_system_email(recipient_email, subject, html_body)
        log_activity(current_user.id, f"Emailed Cinema Pass {booking.booking_reference} to {recipient_email}")
        return jsonify({
            'success': True,
            'message': f"Cinema pass emailed to {recipient_email}. (Logged to diagnostics/emails_sent.log audit file)."
        })
    except Exception as e:
        return jsonify({'success': False, 'message': f"Failed to send email: {str(e)}"}), 500
