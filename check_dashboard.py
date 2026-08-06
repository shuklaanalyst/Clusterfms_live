from app import create_app
from app.models import db, Theater, TheaterScreen, MovieShow, TheaterBooking, ShowSchedule
from datetime import date

app = create_app()
with app.app_context():
    try:
        th_q = Theater.query
        sc_q = TheaterScreen.query
        mv_q = MovieShow.query.filter_by(status='Now Showing')
        bk_q = TheaterBooking.query.filter_by(booking_status='Confirmed')
        rc_q = TheaterBooking.query.order_by(TheaterBooking.created_at.desc())
        sc_sc_q = ShowSchedule.query.filter(ShowSchedule.show_date >= date.today()).order_by(ShowSchedule.show_date.asc(), ShowSchedule.start_time.asc())

        print("Theaters count:", th_q.count())
        print("Screens count:", sc_q.count())
        print("Active movies count:", mv_q.count())
        print("Bookings count:", bk_q.count())
        
        recent_bookings = rc_q.limit(10).all()
        print("Recent bookings count:", len(recent_bookings))
        
        upcoming_schedules = sc_sc_q.limit(10).all()
        print("Upcoming schedules count:", len(upcoming_schedules))

        rev_query = db.session.query(db.func.sum(TheaterBooking.total_amount)).filter_by(booking_status='Confirmed', payment_status='Paid')
        total_revenue = rev_query.scalar() or 0.0
        print("Total revenue:", total_revenue)
    except Exception as e:
        import traceback
        traceback.print_exc()
