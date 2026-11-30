from django.urls import re_path
from . import consumers

websocket_urlpatterns = [
    re_path(r'ws/attendance/(?P<session_id>[^/]+)/$', consumers.AttendanceConsumer.as_asgi()),
    re_path(r'ws/online-classes/(?P<meeting_id>[^/]+)/$', consumers.OnlineClassConsumer.as_asgi()),
]
