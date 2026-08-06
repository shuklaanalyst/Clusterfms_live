from flask import Blueprint

visitor_bp = Blueprint('visitor', __name__)

# Import routes and API endpoints to bind them to visitor_bp
from app.modules.visitor import routes, api

__all__ = ['visitor_bp']
