from flask import Blueprint

masters_bp = Blueprint('masters', __name__, url_prefix='/masters')

from app.modules.masters import routes, api

__all__ = ['masters_bp']
