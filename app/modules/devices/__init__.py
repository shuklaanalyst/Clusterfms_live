from flask import Blueprint

devices_bp = Blueprint('devices', __name__, url_prefix='/devices')

from app.modules.devices import routes, api

__all__ = ['devices_bp']
