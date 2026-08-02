import threading

_thread_locals = threading.local()


def get_current_request():
    return getattr(_thread_locals, "request", None)


class CurrentUserMiddleware:
    """Stashes the current request in thread-local storage so signal handlers
    and service functions can attribute changes to the acting user (SRS §3.24)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        _thread_locals.request = request
        try:
            response = self.get_response(request)
        finally:
            _thread_locals.request = None
        return response
