import asyncio
import json
import unittest
from unittest.mock import patch

from starlette.websockets import WebSocket, WebSocketDisconnect

from app.services.room_connections import close_replaced_socket, remove_connection, send_to_room


class RoomConnectionsTests(unittest.TestCase):
    def test_replaced_socket_close_handles_disconnected_transport(self):
        async def scenario():
            async def receive():
                return {'type': 'websocket.connect'}

            async def send(message):
                if message['type'] == 'websocket.close':
                    raise OSError('transport disconnected')

            socket = WebSocket({'type': 'websocket'}, receive, send)
            await socket.accept()
            await close_replaced_socket(socket)

        asyncio.run(scenario())

    def test_replaced_socket_close_handles_websocket_disconnect(self):
        class DisconnectedSocket:
            async def close(self):
                raise WebSocketDisconnect(code=1006)

        asyncio.run(close_replaced_socket(DisconnectedSocket()))

    def test_replaced_socket_close_preserves_unexpected_errors(self):
        class BrokenSocket:
            async def close(self):
                raise ValueError('unexpected failure')

        with self.assertRaises(ValueError):
            asyncio.run(close_replaced_socket(BrokenSocket()))

    def test_cleanup_removes_only_the_ended_socket(self):
        old_socket = object()
        new_socket = object()
        players = [
            {'name': 'Ada', 'socket': old_socket},
            {'name': 'Ada', 'socket': new_socket},
        ]
        self.assertEqual(
            remove_connection(players, old_socket),
            [{'name': 'Ada', 'socket': new_socket}],
        )

    def test_broadcast_serializes_once_and_preserves_starlette_wire_format(self):
        async def scenario():
            payload = {'type': 'leaderboard', 'scores': [('Çağrı', 120), ('Ada', 100)]}
            frames = []

            async def make_socket():
                async def receive():
                    return {'type': 'websocket.connect'}

                async def send(message):
                    if message['type'] == 'websocket.send':
                        frames.append(message)

                socket = WebSocket({'type': 'websocket'}, receive, send)
                await socket.accept()
                return socket

            reference = await make_socket()
            await reference.send_json(payload)
            expected = frames.pop()
            sockets = [await make_socket() for _ in range(3)]
            rooms = {'123456': [{'name': str(i), 'socket': socket}
                                for i, socket in enumerate(sockets)]}
            with patch('json.dumps', wraps=json.dumps) as dumps:
                await send_to_room(rooms, '123456', payload)
                self.assertEqual(frames, [expected] * 3)
                self.assertEqual(len(rooms['123456']), 3)
                self.assertEqual(dumps.call_count, 1)

        asyncio.run(scenario())

    def test_broadcast_cleanup_preserves_join_during_send(self):
        rooms = {'123456': []}

        class NewSocket:
            async def send_text(self, payload):
                self.payload = payload

        new_socket = NewSocket()

        class FailingSocket:
            async def send_text(self, payload):
                rooms['123456'].append({'name': 'Ada', 'socket': new_socket})
                await asyncio.sleep(0)
                raise RuntimeError('socket closed')

        rooms['123456'].append({'name': 'HOST', 'socket': FailingSocket()})
        asyncio.run(send_to_room(rooms, '123456', {'type': 'players'}))
        self.assertEqual(
            rooms['123456'],
            [{'name': 'Ada', 'socket': new_socket}],
        )


if __name__ == '__main__':
    unittest.main()
