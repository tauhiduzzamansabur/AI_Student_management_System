# WebSocket consumers for live attendance updates and online-class signaling.
# Connection authorization must be reviewed before production deployment.
import json
from channels.generic.websocket import AsyncWebsocketConsumer


class AttendanceConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        self.session_id = self.scope['url_route']['kwargs'].get('session_id')
        self.group_name = f'attendance_{self.session_id}'
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

    async def disconnect(self, close_code):
        await self.channel_layer.group_discard(self.group_name, self.channel_name)

    async def receive(self, text_data=None, bytes_data=None):
        # teacher client doesn't need to send messages in this simple flow
        pass

    async def attendance_update(self, event):
        # event contains 'student_id', 'name', 'status'
        await self.send(text_data=json.dumps(event['payload']))


class OnlineClassConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        self.meeting_id = self.scope['url_route']['kwargs'].get('meeting_id')
        self.group_name = f'online_class_{self.meeting_id}'
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

    async def disconnect(self, close_code):
        await self.channel_layer.group_discard(self.group_name, self.channel_name)

    async def receive(self, text_data=None, bytes_data=None):
        if not text_data:
            return
        await self.channel_layer.group_send(
            self.group_name,
            {'type': 'class_signal', 'payload': text_data, 'sender': self.channel_name},
        )

    async def class_signal(self, event):
        if event.get('sender') != self.channel_name:
            await self.send(text_data=event['payload'])
