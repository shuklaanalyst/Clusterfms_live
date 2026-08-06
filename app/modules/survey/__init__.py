from flask import Blueprint

survey_bp = Blueprint('survey', __name__, url_prefix='/survey')

from app.modules.survey import routes, api

__all__ = ['survey_bp']
