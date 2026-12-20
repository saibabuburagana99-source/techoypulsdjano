"""Native ASGI application for TachyonPulse.

Serves standard Django HTTP views AND real-time WebSocket live profiling streams
at ``/ws/live/`` without requiring extra dependencies like Redis or Channels.
Run with:
    uvicorn tachyonpulse.asgi:application --host 127.0.0.1 --port 8000
"""
import os
from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "tachyonpulse.settings")
django_asgi_app = get_asgi_application()

from profiler.websocket_handler import websocket_application  # noqa: E402


async def application(scope, receive, send):
    if scope["type"] == "websocket":
        await websocket_application(scope, receive, send)
    else:
        await django_asgi_app(scope, receive, send)
