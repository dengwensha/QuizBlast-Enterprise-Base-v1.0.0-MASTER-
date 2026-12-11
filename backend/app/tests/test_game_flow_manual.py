import time
"""End-to-end game flow against a running backend on localhost:8000."""

import asyncio
import json
import uuid
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from websockets.asyncio.client import connect


BASE_URL = 'http://localhost:8000'
WS_URL = 'ws://localhost:8000'


def post(path, payload=None, token=None):
    headers = {'Content-Type': 'application/json'}
    if token:
        headers['Authorization'] = f'Bearer {token}'
    request = Request(
        BASE_URL + path,
        data=json.dumps(payload or {}).encode(),
        headers=headers,
        method='POST',
    )
    try:
        with urlopen(request, timeout=5) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        return error.code, json.load(error)


def get(path, token=None):
    headers = {}
    if token:
        headers['Authorization'] = f'Bearer {token}'
    request = Request(BASE_URL + path, headers=headers, method='GET')
    try:
        with urlopen(request, timeout=5) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        return error.code, json.load(error)


async def receive_until(socket, event_type):
    observed = []
    while True:
        event = json.loads(await asyncio.wait_for(socket.recv(), timeout=5))
        observed.append(event)
        if event.get('type') == event_type:
            return event, observed


async def run_game_flow():
    email = f'game-flow-{uuid.uuid4().hex}@example.com'
    status, registration = await asyncio.to_thread(
        post, '/auth/register', {'email': email, 'password': 'integration-password'}
    )
    assert status == 200 and registration['status'] == 'registered'
    status, login = await asyncio.to_thread(
        post, '/auth/login', {'email': email, 'password': 'integration-password'}
    )
    assert status == 200 and login['access_token']
    token = login['access_token']

    status, quiz = await asyncio.to_thread(post, '/quizzes', {'title': 'Game flow'}, token)
    assert status == 200 and quiz['id']
    quiz_id = quiz['id']
    status, added = await asyncio.to_thread(
        post,
        f'/quizzes/{quiz_id}/questions',
        {'question': 'Two plus two?', 'options': ['4', '3', '2', '1'], 'correct': 0, 'time': 1, 'explanation': 'Two pairs make four.'},
        token,
    )
    assert status == 200 and added['status'] == 'question_added'
    status, room = await asyncio.to_thread(post, f'/create-room/{quiz_id}', None, token)
    assert status == 200 and room['room_pin']
    pin = room['room_pin']
    with urlopen(BASE_URL + f'/room-instance/{pin}', timeout=5) as response:
        instance = json.load(response)['instance_id']

    status, _ = await asyncio.to_thread(get, f'/host/rooms/{pin}/display-key')
    assert status == 401
    status, issued = await asyncio.to_thread(get, f'/host/rooms/{pin}/display-key', token)
    assert status == 200 and len(issued['display_key']) == 64
    display_key = issued['display_key']
    other_email = f'other-{uuid.uuid4().hex}@example.com'
    status, _ = await asyncio.to_thread(post, '/auth/register',
        {'email': other_email, 'password': 'integration-password'})
    assert status == 200
    status, other = await asyncio.to_thread(post, '/auth/login',
        {'email': other_email, 'password': 'integration-password'})
    assert status == 200
    status, _ = await asyncio.to_thread(get, f'/host/rooms/{pin}/display-key', other['access_token'])
    assert status == 403
    for protocols in (None, ['quizblast-display', '0'*64],
                      ['quizblast-display-owner', other['access_token']],
                      ['quizblast-display-owner', 'invalid-token']):
        async with connect(f'{WS_URL}/ws/{pin}/DISPLAY?instance={instance}',
                           subprotocols=protocols) as denied:
            event = json.loads(await asyncio.wait_for(denied.recv(), timeout=5))
            assert event == {'type': 'join_error', 'reason': 'display_unauthorized'}

    async with connect(f'{WS_URL}/ws/{pin}/HOST?instance=wrong',
                       subprotocols=['quizblast-host', token]) as denied:
        event = json.loads(await asyncio.wait_for(denied.recv(), timeout=5))
        assert event == {'type': 'join_error', 'reason': 'room_instance_mismatch'}

    async with connect(f'{WS_URL}/ws/{pin}/HOST?instance={instance}') as denied:
        event = json.loads(await asyncio.wait_for(denied.recv(), timeout=5))
        assert event == {'type': 'join_error', 'reason': 'host_unauthorized'}

    async with connect(
        f'{WS_URL}/ws/{pin}/host?instance={instance}', subprotocols=['quizblast-host', 'invalid-token']
    ) as denied:
        event = json.loads(await asyncio.wait_for(denied.recv(), timeout=5))
        assert event == {'type': 'join_error', 'reason': 'host_unauthorized'}

    async with connect(
        f'{WS_URL}/ws/{pin}/HOST?instance={instance}', subprotocols=['quizblast-host', token]
    ) as host:
        assert host.subprotocol == 'quizblast-host'
        async with connect(f'{WS_URL}/ws/{pin}/Ada?instance={instance}') as player:
            async with connect(f'{WS_URL}/ws/{pin}/DISPLAY?instance={instance}', subprotocols=['quizblast-display', display_key]) as display:
                async with connect(f'{WS_URL}/ws/{pin}/DISPLAY?instance={instance}', subprotocols=['quizblast-display', '0'*64]) as attacker:
                    assert json.loads(await asyncio.wait_for(attacker.recv(), timeout=5)) == {'type':'join_error','reason':'display_unauthorized'}
                status, started = await asyncio.to_thread(post, f'/start-game/{pin}', None, token)
                assert status == 200 and started['status'] == 'started'

                deadlines = []
                for socket in (host, player, display):
                    question, events = await receive_until(socket, 'question')
                    deadlines.append(question['deadline_epoch'])
                    assert question['question_duration'] == 1
                    assert 0 < question['preparation_remaining'] <= 3
                    assert 3.5 < question['deadline_epoch'] - question['server_time_epoch'] <= 4
                    assert question['question'] == 'Two plus two?'
                    assert question.get('is_snapshot', False) is False
                    assert 'explanation' not in question
                    assert any(
                        event.get('type') == 'players'
                        and set(event['players']) == {'HOST', 'Ada', 'DISPLAY'}
                        for event in events
                    )

                assert len(set(deadlines)) == 1
                status, rejected = await asyncio.to_thread(
                    post, f'/start-game/{pin}', None, token
                )
                assert status == 409 and rejected['detail'] == 'game_already_running'

                status, rejected = await asyncio.to_thread(
                    post, f'/next-question/{pin}', None, token
                )
                assert status == 409 and rejected['detail'] == 'leaderboard_not_revealed'

                await player.send(json.dumps({'type': 'answer', 'answer': 0}))
                early, _ = await receive_until(player, 'answer_status')
                assert early['status'] == 'rejected', early
                status, paused = await asyncio.to_thread(post, f'/pause-game/{pin}', None, token)
                assert status == 200 and 1 < paused['remaining'] <= 4, paused
                await asyncio.sleep(.35)
                status, resumed = await asyncio.to_thread(post, f'/resume-game/{pin}', None, token)
                assert status == 200, resumed
                resumed_deadlines = []
                for socket in (host, player, display):
                    question, _ = await receive_until(socket, 'question')
                    assert question['is_snapshot'] is True and question['paused'] is False
                    assert question['time'] == 1 and question['preparation_remaining'] > 0
                    assert abs(question['deadline_epoch'] - question['server_time_epoch'] - paused['remaining']) < .5
                    resumed_deadlines.append(question['deadline_epoch'])
                    # Consume and verify the complete resume snapshot before
                    # observing publications caused by the next answer.
                    stage, snapshot_events = await receive_until(socket, 'game_stage')
                    assert stage['phase'] == 'question' and stage['index'] == question['index']
                    assert any(event.get('type') == 'answer_count' and
                               event['count'] == 0 for event in snapshot_events)
                    assert any(event.get('type') == 'leaderboard' and
                               event['scores'] == [['Ada', 0]] for event in snapshot_events)
                assert len(set(resumed_deadlines)) == 1
                await asyncio.sleep(max(0, question['deadline_epoch'] - question['question_duration'] - time.time()) + .05)
                await player.send(json.dumps({'type': 'answer', 'answer': 0}))
                for socket in (host, player, display):
                    result, events = await receive_until(socket, 'question_result')
                    assert result['correct'] == 0 and result['stats'] == [1, 0, 0, 0]
                    assert result['explanation'] == 'Two pairs make four.'
                    assert any(
                        event.get('type') == 'answer_count' and event['count'] == 1
                        for event in events
                    )
                    if socket is player:
                        assert any(
                            event.get('type') == 'answer_status' and event['status'] == 'accepted'
                            for event in events
                        )
                        assert any(
                            event.get('type') == 'leaderboard'
                            and event['scores'][0][0] == 'Ada'
                            and 100 <= event['scores'][0][1] <= 110
                            for event in events
                        )
                    else:
                        assert not any(
                            event.get('type') == 'leaderboard' for event in events
                        )
                    board, _ = await receive_until(socket, 'leaderboard')
                    assert len(board['scores']) == 1
                    assert board['scores'][0][0] == 'Ada'
                    assert 100 <= board['scores'][0][1] <= 110
                    if socket is host:
                        expected_ranking = board['scores']
                    else:
                        assert board['scores'] == expected_ranking

                status, rejected = await asyncio.to_thread(
                    post, f'/next-question/{pin}', None, token
                )
                assert status == 409 and rejected['detail'] == 'leaderboard_not_revealed'

                status, revealed = await asyncio.to_thread(
                    post, f'/reveal-leaderboard/{pin}', None, token
                )
                assert status == 200 and revealed['status'] == 'leaderboard'
                for socket in (host, player, display):
                    while True:
                        stage, _ = await receive_until(socket, 'game_stage')
                        if stage['phase'] == 'leaderboard':
                            break
                        assert stage['phase'] == 'result'

                status, rejected = await asyncio.to_thread(
                    post, f'/reveal-leaderboard/{pin}', None, token
                )
                assert status == 200 and rejected['status'] == 'leaderboard'
                assert rejected['already_revealed'] is True

                status, advanced = await asyncio.to_thread(
                    post, f'/next-question/{pin}', None, token
                )
                assert status == 200 and advanced['status'] == 'game_over'
                for socket in (host, player, display):
                    _, events = await receive_until(socket, 'game_over')
                    assert any(event.get('type') == 'leaderboard' and
                               event['scores'] == expected_ranking for event in events)

                status, reports = await asyncio.to_thread(get, '/host/quiz-reports', token)
                assert status == 200 and len(reports['items']) == 1, reports
                summary = reports['items'][0]
                assert summary['instance_id'] == instance and summary['participant_count'] == 1
                report_path = '/host/quiz-reports/' + summary['id']
                status, detail = await asyncio.to_thread(get, report_path, token)
                assert status == 200 and detail['ranking'][0]['name'] == 'Ada'
                assert 100 <= detail['ranking'][0]['score'] <= 110
                status, _ = await asyncio.to_thread(get, report_path)
                assert status == 401
                status, _ = await asyncio.to_thread(get, report_path, other['access_token'])
                assert status == 404
                status, foreign = await asyncio.to_thread(get, '/host/quiz-reports', other['access_token'])
                assert status == 200 and foreign['items'] == []

                status, rejected = await asyncio.to_thread(
                    post, f'/next-question/{pin}', None, token
                )
                assert status == 409 and rejected['detail'] == 'leaderboard_not_revealed'

                for attempt in range(20):
                    status, replay = await asyncio.to_thread(
                        post, f'/start-game/{pin}', None, token
                    )
                    if status == 200:
                        break
                    assert status == 409 and replay['detail'] == 'game_already_running'
                    await asyncio.sleep(0.1)
                assert status == 200 and replay['status'] == 'started'

                for socket in (host, player, display):
                    question, _ = await receive_until(socket, 'question')
                    assert question['index'] == 0
                    assert question.get('is_snapshot', False) is False
                    assert 'explanation' not in question

                await asyncio.sleep(max(0, question['deadline_epoch'] - question['question_duration'] - time.time()) + .05)
                await player.send(json.dumps({'type': 'answer', 'answer': 1}))
                for socket in (host, player, display):
                    result, events = await receive_until(socket, 'question_result')
                    assert result['stats'] == [0, 1, 0, 0]
                    assert result['explanation'] == 'Two pairs make four.'
                    if socket is player:
                        assert any(
                            event.get('type') == 'answer_status' and event['status'] == 'accepted'
                            for event in events
                        )
                        assert any(
                            event.get('type') == 'leaderboard'
                            and event['scores'] == [['Ada', 0]]
                            for event in events
                        )
                    else:
                        assert not any(
                            event.get('type') == 'leaderboard' for event in events
                        )
                    board, _ = await receive_until(socket, 'leaderboard')
                    assert board['scores'] == [['Ada', 0]]
                status, unchanged = await asyncio.to_thread(get, report_path, token)
                assert status == 200 and unchanged == detail
                status, ended = await asyncio.to_thread(post, f'/end-game/{pin}', None, token)
                assert status == 200 and ended['status'] == 'completed'
                for socket in (host, player, display):
                    _, events = await receive_until(socket, 'game_over')
                    assert any(event.get('type') == 'leaderboard' and
                               event['scores'] == [['Ada', 0]] for event in events)
                status, repeated = await asyncio.to_thread(get, '/host/quiz-reports?instance_id='+instance, token)
                assert status == 200 and len(repeated['items']) == 2
                assert repeated['items'][0]['id'] != summary['id']
                status, closed = await asyncio.to_thread(post, f'/close-room/{pin}', None, token)
                assert status == 200
                status, retained = await asyncio.to_thread(get, report_path, token)
                assert status == 200 and retained == detail

    status, room = await asyncio.to_thread(post, f'/create-room/{quiz_id}', None, token)
    assert status == 200 and room['room_pin']
    pin = room['room_pin']
    with urlopen(BASE_URL + f'/room-instance/{pin}', timeout=5) as response:
        instance = json.load(response)['instance_id']
    async with connect(
        f'{WS_URL}/ws/{pin}/HOST?instance={instance}', subprotocols=['quizblast-host', token]
    ) as host:
        ada, bora = await asyncio.gather(
            connect(f'{WS_URL}/ws/{pin}/Ada?instance={instance}'),
            connect(f'{WS_URL}/ws/{pin}/Bora?instance={instance}'),
        )
        try:
            for socket in (host, ada, bora):
                while True:
                    event = json.loads(await asyncio.wait_for(socket.recv(), timeout=5))
                    if event.get('type') == 'players' and set(event['players']) == {
                        'HOST', 'Ada', 'Bora'
                    }:
                        break

            status, started = await asyncio.to_thread(post, f'/start-game/{pin}', None, token)
            assert status == 200 and started['status'] == 'started'
            for socket in (host, ada, bora):
                await receive_until(socket, 'question')

            status, ended = await asyncio.to_thread(post, f'/end-game/{pin}', None, token)
            assert status == 200 and ended['status'] == 'completed'
            for socket in (host, ada, bora):
                await receive_until(socket, 'game_over')

            status, rooms = await asyncio.to_thread(get, '/host/rooms', token)
            assert status == 200
            assert any(
                room['pin'] == pin
                and room['phase'] == 'completed'
                and room['status'] == 'completed'
                for room in rooms
            )

            status, rejected = await asyncio.to_thread(post, f'/end-game/{pin}', None, token)
            assert status == 409 and rejected['detail'] == 'game_not_running'

            status, restarted = await asyncio.to_thread(post, f'/start-game/{pin}', None, token)
            assert status == 200 and restarted['status'] == 'started'
            for socket in (host, ada, bora):
                question, _ = await receive_until(socket, 'question')

            await asyncio.sleep(max(0, question['deadline_epoch'] - question['question_duration'] - time.time()) + .05)
            await ada.send(json.dumps({'type': 'answer', 'answer': 0}))
            for socket in (host, ada, bora):
                result, events = await receive_until(socket, 'question_result')
                assert result['stats'] == [1, 0, 0, 0]
                assert any(
                    event.get('type') == 'answer_count'
                    and event['count'] == 1
                    and event['total'] == 2
                    for event in events
                )
        finally:
            await asyncio.gather(ada.close(), bora.close())


if __name__ == '__main__':
    asyncio.run(run_game_flow())
    print('Host/player/display game flow passed.')
