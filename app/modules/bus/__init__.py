from flask import Blueprint

bus_bp = Blueprint('bus', __name__, url_prefix='/bus')

from app.modules.bus import routes, api

__all__ = ['bus_bp']
