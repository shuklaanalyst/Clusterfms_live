import os
import sys
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(project_root)
sys.path.append(os.path.join(project_root, 'database'))

from sqlalchemy import func

@reports_bp.route('/analytics', methods=['GET'])
@login_required
def analytics():
    if current_user.role not in ['SUPER ADMIN', 'admin']:
        abort(403)
        
    # Revenue aggregation
    revenue_data = db.session.query(
        Facility.name,
        func.sum(Booking.applied_charge).label('total_charges'),
        func.sum(Facility.deposit).label('total_deposits')
    ).join(Booking, Booking.facility_id == Facility.id).filter(
        Booking.status == 'Approved',
        Booking.is_active == True
    ).group_by(Facility.name).order_by(Facility.name).all()
    
    rev_labels = [r[0] for r in revenue_data]
    rev_charges = [float(r[1] or 0) for r in revenue_data]
    rev_deposits = [float(r[2] or 0) for r in revenue_data]
    
    # Facility Utilization by month
    utilization_data = db.session.query(
        Facility.name,
        func.count(Booking.id)
    ).join(Booking, Booking.facility_id == Facility.id).filter(
        Booking.status == 'Approved',
        Booking.is_active == True
    ).group_by(Facility.name).order_by(Facility.name).all()
    
    util_labels = [r[0] for r in utilization_data]
    util_counts = [r[1] for r in utilization_data]
    
    return render_template(
        'reports/analytics.html',
        rev_labels=rev_labels, rev_charges=rev_charges, rev_deposits=rev_deposits,
        util_labels=util_labels, util_counts=util_counts,
        title="Analytics Dashboard"
    )
