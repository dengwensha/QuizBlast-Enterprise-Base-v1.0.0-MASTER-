import asyncio
import json

from starlette.websockets import WebSocketDisconnect


def remove_connection(players, websocket):
    """Remove only the connection that ended, preserving a newer session."""
    return [player for player in players if player['socket'] is not websocket]


def remove_failed_connections(players, failed_sockets):
    """Filter the current room state, including joins made during a broadcast."""
    return [
        player for player in players
        if all(player['socket'] is not failed for failed in failed_sockets)
    ]


async def send_to_room(rooms, room_pin, payload):
    failed = []
    players = tuple(rooms.get(room_pin, []))
    if not players:
        return
    # Match Starlette WebSocket.send_json's text frame encoding once per broadcast.
    message = json.dumps(payload, separators=(',', ':'), ensure_ascii=False)
    for player in players:
        try:
            await player['socket'].send_text(message)
        except Exception:
            failed.append(player['socket'])
    if failed:
        rooms[room_pin] = remove_failed_connections(rooms.get(room_pin, []), failed)


async def close_replaced_socket(websocket):
    """A disconnected old transport must not prevent a verified replacement."""
    try:
        await websocket.close()
    except (WebSocketDisconnect, OSError):
        pass


class _RosterBatch:
    def __init__(self):
        self.collecting = True
        self.task = None


class PlayerRosterBroadcaster:
    """Coalesce roster updates without changing the players wire contract.

    A joining socket waits for its batch before receiving its state snapshot.
    Updates arriving during a send form a later batch, so a new socket is
    included and older roster batches cannot overtake newer ones.
    """

    def __init__(self, rooms, instances):
        self.rooms = rooms
        self.instances = instances
        self._batches = {}

    async def publish(self, room_pin, instance_id, delay=0.0):
        if instance_id is None or self.instances.get(room_pin) != instance_id:
            return
        key = (room_pin, instance_id)
        batch = self._batches.get(key)
        if batch is None or not batch.collecting:
            previous = batch.task if batch is not None else None
            batch = _RosterBatch()
            self._batches[key] = batch
            batch.task = asyncio.create_task(
                self._flush(key, batch, previous, delay)
            )
            # A disconnected/cancelled caller must not cancel a shared batch
            # or leave an unobserved exception if every waiter goes away.
            batch.task.add_done_callback(self._observe_completion)
        await asyncio.shield(batch.task)

    @staticmethod
    def _observe_completion(task):
        if not task.cancelled():
            task.exception()

    async def _flush(self, key, batch, previous, delay):
        room_pin, instance_id = key
        try:
            if previous is not None:
                await asyncio.gather(previous, return_exceptions=True)
            if delay:
                await asyncio.sleep(delay)
            batch.collecting = False
            if self.instances.get(room_pin) != instance_id or room_pin not in self.rooms:
                return
            await send_to_room(self.rooms, room_pin, {
                'type': 'players',
                'players': [player['name'] for player in self.rooms[room_pin]],
            })
        finally:
            if self._batches.get(key) is batch:
                self._batches.pop(key, None)
