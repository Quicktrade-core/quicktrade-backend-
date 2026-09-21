# core/decorators.py
from functools import wraps
from django.http import JsonResponse


def api_login_required(view_func):
    """
    Like @login_required, but for API endpoints.

    - If the user is authenticated (session), call the view.
    - Otherwise, try the 'Authorization: Token <key>' header.
    - If still not, return JSON 401 instead of redirecting to a login page.
    """
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        # 1. Session auth
        if request.user and request.user.is_authenticated:
            return view_func(request, *args, **kwargs)

        # 2. Token auth
        auth_header = request.headers.get('Authorization', '')
        if auth_header.startswith('Token '):
            token_key = auth_header.split(' ', 1)[1].strip()
            try:
                from rest_framework.authtoken.models import Token
                token = Token.objects.select_related('user').get(key=token_key)
                request.user = token.user
                return view_func(request, *args, **kwargs)
            except Exception:
                pass

        # 3. Not authenticated
        return JsonResponse({
            'success': False,
            'error': 'Authentication required.',
            'code': 'NOT_AUTHENTICATED',
        }, status=401)

    return _wrapped