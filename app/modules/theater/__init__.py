from flask import Blueprint

theater_bp = Blueprint('theater', __name__, url_prefix='/theater')

from app.modules.theater import routes, api

__all__ = ['theater_bp']
