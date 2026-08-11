import os
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
import django
django.setup()
from django.contrib.auth import get_user_model
from django.test import Client
User = get_user_model()
username = 'temp_admin'
password = 'temp_pass_123'
user = User.objects.filter(username=username).first()
if not user:
    user = User.objects.create_superuser(username=username, email='temp@example.com', password=password)
else:
    user.is_superuser = True
    user.is_staff = True
    user.set_password(password)
    user.save()
client = Client()
login = client.login(username=username, password=password)
print('login', login)
for path in ['/', '/students/enrolled-list/', '/students/enroll/']:
    resp = client.get(path)
    print('PATH', path, 'status', resp.status_code)
    if resp.status_code != 200:
        print(resp.content.decode('utf-8', errors='replace'))
    else:
        print('OK', len(resp.content))
