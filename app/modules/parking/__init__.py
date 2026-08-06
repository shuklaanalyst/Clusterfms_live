from flask import Blueprint

parking_bp = Blueprint('parking', __name__, url_prefix='/parking')

from app.modules.parking import routes, api

__all__ = ['parking_bp']
