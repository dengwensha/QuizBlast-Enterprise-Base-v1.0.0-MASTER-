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


class PerfTelemetryTests(unittest.TestCase):
    def test_disabled_and_unknown_metrics_are_ignored(self):
        from app.services.perf_telemetry import PerfTelemetry
        disabled = PerfTelemetry()
        with disabled.measure('ws_accept'):
            pass
        disabled.observe('loop_lag', 1)
        self.assertEqual(disabled.drain(), {})
        enabled = PerfTelemetry(True)
        enabled.observe('unexpected_metric', 1)
        enabled.observe('ws_accept', float('nan'))
        self.assertEqual(enabled.drain(), {})

    def test_bounded_samples_and_nearest_rank(self):
        from app.services.perf_telemetry import PerfTelemetry
        t = PerfTelemetry(True, capacity=3)
        for n in (1, 2, 3, 4):
            t.observe('loop_lag', n / 1000)
        self.assertEqual(t.drain(), {'loop_lag': {
            'count': 4, 'sampled': 3, 'p50_ms': 3,
            'p95_ms': 4, 'max_ms': 4}})
        self.assertEqual(t.drain(), {})

    def test_measure_preserves_exception_and_lifecycle(self):
        from app.services.perf_telemetry import PerfTelemetry
        async def scenario():
            t = PerfTelemetry(True)
            with self.assertRaises(ValueError):
                with t.measure('ws_accept'):
                    raise ValueError('test')
            self.assertEqual(t.drain()['ws_accept']['count'], 1)
            t.start()
            task = t.task
            t.start()
            self.assertIs(t.task, task)
            await asyncio.sleep(.06)
            await t.stop()
            self.assertIsNone(t.task)
            self.assertTrue(task.done())
            self.assertGreaterEqual(t.drain()['loop_lag']['count'], 1)
        asyncio.run(scenario())


class RoomQuestionCacheTests(unittest.TestCase):
    def test_instance_and_quiz_identity_and_close(self):
        from app.services.room_question_cache import RoomQuestionCache
        from unittest.mock import Mock
        cache = RoomQuestionCache()
        load = Mock(return_value=[{'id': 1}])
        first = cache.get('pin', 'one', 1, load)
        self.assertIs(cache.get('pin', 'one', 1, load), first)
        self.assertEqual(load.call_count, 1)
        cache.get('pin', 'two', 1, load)
        cache.get('pin', 'one', 2, load)
        self.assertEqual(load.call_count, 3)
        cache.discard('pin', 'one')
        cache.get('pin', 'two', 1, load)
        cache.get('pin', 'one', 1, load)
        self.assertEqual(load.call_count, 4)

    def test_eviction_and_failed_or_empty_load(self):
        from app.services.room_question_cache import RoomQuestionCache
        from unittest.mock import Mock
        cache = RoomQuestionCache(capacity=1)
        load = Mock(side_effect=[RuntimeError('db'), [], [1], [2], [3]])
        with self.assertRaises(RuntimeError):
            cache.get('a', 'one', 1, load)
        self.assertEqual(cache.get('a', 'one', 1, load), [])
        self.assertEqual(cache.get('a', 'one', 1, load), [1])
        self.assertEqual(cache.get('b', 'two', 2, load), [2])
        self.assertEqual(cache.get('a', 'one', 1, load), [3])
        self.assertEqual(load.call_count, 5)

    def test_uninitialized_instance_not_cached(self):
        from app.services.room_question_cache import RoomQuestionCache
        from unittest.mock import Mock
        cache = RoomQuestionCache()
        load = Mock(return_value=[1])
        cache.get('pin', None, 1, load)
        cache.get('pin', None, 1, load)
        self.assertEqual(load.call_count, 2)


if __name__ == '__main__':
    unittest.main()
