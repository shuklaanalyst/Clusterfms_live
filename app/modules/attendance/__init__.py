from flask import Blueprint

attendance_bp = Blueprint('attendance', __name__, url_prefix='/attendance')
staff_attendance_bp = Blueprint('staff_attendance', __name__, url_prefix='/staff-attendance')

from app.modules.attendance import routes, api

__all__ = ['attendance_bp', 'staff_attendance_bp']
