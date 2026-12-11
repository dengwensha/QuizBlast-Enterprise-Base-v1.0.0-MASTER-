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
