from functools import wraps
from flask import request, jsonify, abort
from flask_login import current_user

def roles_required(*roles):
    """
    Decorator enforcing role-based access control.
    Returns 403 JSON response for API clients or abort(403) for HTML clients.
    """
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if not current_user.is_authenticated or current_user.role not in roles:
                if (request.headers.get('Accept') == 'application/json' or
                        request.headers.get('Content-Type', '').startswith('application/json') or
                        '/api/' in request.path):
                    return jsonify({'success': False, 'message': 'Access denied. Insufficient role permissions.'}), 403
                abort(403)
            return f(*args, **kwargs)
        return decorated_function
    return decorator
