"""
ASGI config for config project.

It exposes the ASGI callable as a module-level variable named ``application``.

For more information on this file, see
https://docs.djangoproject.com/en/6.0/howto/deployment/asgi/
"""

import os

# ASGI serves normal HTTP and, when Channels is installed, WebSocket routes for
# live attendance and online-class signaling.
from django.core.asgi import get_asgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

try:
	from channels.routing import ProtocolTypeRouter, URLRouter
	import accounts.routing

	django_asgi_app = get_asgi_application()

	application = ProtocolTypeRouter({
		"http": django_asgi_app,
		"websocket": URLRouter(
			accounts.routing.websocket_urlpatterns
		),
	})
except Exception:
	# Channels not available or import failed — fall back to default ASGI application
	application = get_asgi_application()
