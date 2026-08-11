import os
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
import django
django.setup()
from django.test import Client
c = Client()
r = c.get('/')
print(r.status_code)
print(r.content[:1000].decode('utf-8', errors='replace'))
