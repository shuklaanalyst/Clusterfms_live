from flask import Blueprint

user_accounts_bp = Blueprint('user_accounts', __name__, url_prefix='/user-accounts')

from app.modules.user_accounts import routes, api

__all__ = ['user_accounts_bp']
