from flask import Blueprint

bookings_bp = Blueprint('bookings', __name__, url_prefix='/bookings')

from app.modules.bookings import routes, api

__all__ = ['bookings_bp']
