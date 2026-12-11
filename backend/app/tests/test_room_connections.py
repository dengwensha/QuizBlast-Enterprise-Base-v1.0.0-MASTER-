import asyncio
import json
import unittest
from unittest.mock import patch

from starlette.websockets import WebSocket, WebSocketDisconnect

from app.services.room_connections import PlayerRosterBroadcaster, close_replaced_socket, remove_connection, send_to_room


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


class PlayerRosterBroadcasterTests(unittest.TestCase):
    class Socket:
        def __init__(self):
            self.frames = []

        async def send_text(self, payload):
            self.frames.append(json.loads(payload))

    def test_concurrent_updates_share_latest_roster_and_cleanup(self):
        async def scenario():
            a, b = self.Socket(), self.Socket()
            rooms = {'pin': [{'name': 'Ada', 'socket': a}]}
            instances = {'pin': 'one'}
            broadcaster = PlayerRosterBroadcaster(rooms, instances)
            first = asyncio.create_task(broadcaster.publish('pin', 'one', .02))
            await asyncio.sleep(0)
            rooms['pin'].append({'name': 'Bob', 'socket': b})
            second = asyncio.create_task(broadcaster.publish('pin', 'one', .02))
            await asyncio.gather(first, second)
            expected = [{'type': 'players', 'players': ['Ada', 'Bob']}]
            self.assertEqual(a.frames, expected)
            self.assertEqual(b.frames, expected)
            self.assertEqual(broadcaster._batches, {})
        asyncio.run(scenario())

    def test_join_during_send_gets_next_ordered_batch(self):
        async def scenario():
            entered, release = asyncio.Event(), asyncio.Event()
            class SlowSocket(self.Socket):
                async def send_text(self, payload):
                    entered.set()
                    await release.wait()
                    await super().send_text(payload)
            a, b = SlowSocket(), self.Socket()
            rooms = {'pin': [{'name': 'Ada', 'socket': a}]}
            broadcaster = PlayerRosterBroadcaster(rooms, {'pin': 'one'})
            first = asyncio.create_task(broadcaster.publish('pin', 'one'))
            await entered.wait()
            rooms['pin'].append({'name': 'Bob', 'socket': b})
            second = asyncio.create_task(broadcaster.publish('pin', 'one'))
            await asyncio.sleep(0)
            self.assertFalse(second.done())
            release.set()
            await asyncio.gather(first, second)
            self.assertEqual([x['players'] for x in a.frames], [['Ada'], ['Ada', 'Bob']])
            self.assertEqual([x['players'] for x in b.frames], [['Ada', 'Bob']])
        asyncio.run(scenario())

    def test_cancelled_waiter_does_not_cancel_shared_publish(self):
        async def scenario():
            a = self.Socket()
            broadcaster = PlayerRosterBroadcaster(
                {'pin': [{'name': 'Ada', 'socket': a}]}, {'pin': 'one'})
            first = asyncio.create_task(broadcaster.publish('pin', 'one', .02))
            await asyncio.sleep(0)
            second = asyncio.create_task(broadcaster.publish('pin', 'one', .02))
            await asyncio.sleep(0)
            first.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await first
            await second
            self.assertEqual(len(a.frames), 1)
        asyncio.run(scenario())

    def test_stale_room_batch_cannot_publish_to_reused_pin(self):
        async def scenario():
            a, b = self.Socket(), self.Socket()
            rooms = {'pin': [{'name': 'Ada', 'socket': a}]}
            instances = {'pin': 'one'}
            broadcaster = PlayerRosterBroadcaster(rooms, instances)
            old = asyncio.create_task(broadcaster.publish('pin', 'one', .02))
            await asyncio.sleep(0)
            instances['pin'] = 'two'
            rooms['pin'] = [{'name': 'Bob', 'socket': b}]
            await broadcaster.publish('pin', 'two')
            await old
            self.assertEqual(a.frames, [])
            self.assertEqual(b.frames, [{'type': 'players', 'players': ['Bob']}])
            self.assertEqual(broadcaster._batches, {})
        asyncio.run(scenario())


if __name__ == '__main__':
    unittest.main()
