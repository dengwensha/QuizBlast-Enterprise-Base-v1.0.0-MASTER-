set -euo pipefail
echo 'QB_FRANKFURT_RUNNER_START'
run_root="$(mktemp -d)"
cleanup() { rm -rf "$run_root" "${tempdir:-}"; }
trap cleanup EXIT
cd "$run_root"
python -m venv "$run_root/venv"
. "$run_root/venv/bin/activate"
python -m pip --disable-pip-version-check install --quiet 'websockets==16.0'
mkdir -p tools/perf
python - <<'PYTHON'
import hashlib
from pathlib import Path
from urllib.request import urlopen

url = "https://raw.githubusercontent.com/dengwensha/QuizBlast-Enterprise-Base-v1.0.0-MASTER-/cedb05753a86c955f457c911b1c0de54cfc30c3e/tools/perf/quiz_load.py"
with urlopen(url, timeout=25) as response:
    data = response.read(50000)
assert hashlib.sha256(data).hexdigest() == "c88597aa7377a34f576016a45465a15ad82acb2280adff0524180a92b24397e7"
Path("tools/perf/quiz_load.py").write_bytes(data)
PYTHON
set -euo pipefail
tempdir="$(mktemp -d)"
cat > "$tempdir/prepare.py" <<'PY'
import asyncio
import json
import secrets
import time
from pathlib import Path
from urllib.request import Request, urlopen
from websockets.asyncio.client import connect

ORIGIN = "https://quizblast-perf-a7feda3.onrender.com"
SOCKET = ORIGIN.replace("https:", "wss:")
ROOT = Path(__file__).parent

def api(path, data=None, token=None):
    body = json.dumps(data).encode() if data is not None else None
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    with urlopen(Request(ORIGIN + "/api" + path, data=body, headers=headers), timeout=15) as response:
        return json.load(response)

async def receive(ws, match):
    async with asyncio.timeout(8):
        while True:
            event = json.loads(await ws.recv())
            if match(event):
                return event

async def measure(credentials):
    token = api("/auth/login", credentials)["access_token"]
    quiz = api("/quizzes", {"title":"Synthetic clock verification"}, token)["id"]
    api(f"/quizzes/{quiz}/questions", {"question":"Clock verification", "options":["A","B","C","D"], "correct":0,"time":30}, token)
    pin = api(f"/create-room/{quiz}", {}, token)["room_pin"]
    instance = api(f"/room-instance/{pin}")["instance_id"]
    def url(name):
        return f"{SOCKET}/ws/{pin}/{name}?instance={instance}"
    try:
        async with (connect(url("HOST"), subprotocols=["quizblast-host",token], open_timeout=12) as host,
                    connect(url("CLOCK-READY"), open_timeout=12) as player):
            await receive(player, lambda e:e.get("type")=="player_session")
            result = await asyncio.to_thread(api, f"/start-game/{pin}", {}, token)
            if result.get("status") != "started":
                raise RuntimeError(f"Start refused: {result.get('status')}")
            await receive(host, lambda e:e.get("type")=="question")
            async def sample(index):
                sent = time.time()
                async with connect(url(f"CLOCK-{index}"),open_timeout=12) as ws:
                    event = await receive(ws,lambda e:e.get("type")=="question" and e.get("is_snapshot"))
                    received = time.time()
                return (event["server_time_epoch"]-received)*1000, (event["server_time_epoch"]-sent)*1000
            samples = await asyncio.gather(*(sample(i) for i in range(5)))
            lower, upper = max(x[0] for x in samples), min(x[1] for x in samples)
            if lower > upper:
                raise RuntimeError("Clock offset intervals do not overlap")
            bound = max(abs(lower),abs(upper))
            print(json.dumps({"offset_lower_ms":round(lower,2),"offset_upper_ms":round(upper,2),"clock_error_bound_ms":round(bound+2,2),"samples":len(samples)}))
    finally:
        api(f"/end-game/{pin}", {}, token)

path = ROOT / "host.json"
assert api("/release-features") == {"poll_enabled": False}
if not path.exists():
    creds = {"email":f"perf-{secrets.token_hex(6)}@example.test","password":"Aa9!" + secrets.token_urlsafe(30)}
    api("/auth/register", creds)
    path.touch(mode=0o600, exist_ok=False)
    path.write_text(json.dumps(creds))
asyncio.run(measure(json.loads(path.read_text())))
PY
echo "Acceptance begin $(date -u +%FT%TZ)"
python - <<'PY'
from pathlib import Path

path = Path("tools/perf/quiz_load.py")
source = path.read_text()
anchor = "    def request(method, path, data=None, token=None):"
original = """        start = time.monotonic()
        with urlopen(Request(base + args.api_prefix + path, data=body, headers=headers, method=method), timeout=30) as response:
            result = json.load(response)
        http_ms.append((time.monotonic() - start) * 1000)
"""
setup = """    from http.client import HTTPSConnection
    from threading import Lock

    mode = os.environ['QB_HTTP_CONNECTION_MODE']
    require(mode in ('fresh', 'reuse'), 'Unknown connection mode')
    pooled = HTTPSConnection(origin.hostname, origin.port, timeout=30)
    request_lock = Lock()

"""
replacement = """        headers['User-Agent'] = 'Python-urllib/3.12'
        headers['Connection'] = 'close' if mode == 'fresh' else 'keep-alive'
        with request_lock:
            connection = HTTPSConnection(origin.hostname, origin.port, timeout=30) if mode == 'fresh' else pooled
            start = time.monotonic()
            reused = connection.sock is not None
            connect_ms = 0.0
            try:
                if not reused:
                    connection.connect()
                    connect_ms = (time.monotonic() - start) * 1000
                connection.request(method, args.api_prefix + path, body=body, headers=headers)
                with connection.getresponse() as response:
                    require(200 <= response.status < 300, 'HTTP control request rejected')
                    result = json.load(response)
                    timings = [field.strip().split('=', 1)[1]
                               for value in response.headers.get_all('Server-Timing', [])
                               for field in value.split(',')
                               if field.strip().startswith('quiz-app;dur=')]
            except BaseException:
                connection.close()
                raise
            finally:
                if mode == 'fresh':
                    connection.close()
            total_ms = (time.monotonic() - start) * 1000

        http_ms.append(total_ms)
        server_ms = float(timings[0]) if timings else None
        parts = path.strip('/').split('/')
        operation = parts[0]
        if path == '/auth/login':
            operation = 'auth/login'
        elif operation == 'quizzes' and parts[-1] == 'questions':
            operation = 'quizzes/questions'
        print(json.dumps({
            'mode': mode, 'http_operation': operation, 'method': method,
            'connection_reused': reused,
            'https_connect_ms': round(connect_ms, 2),
            'server_elapsed_ms': server_ms,
            'http_elapsed_ms': round(total_ms, 2),
            'remaining_ms': round(total_ms - connect_ms - server_ms, 2)
                if server_ms is not None else None,
        }), flush=True)
"""
assert source.count(anchor) == source.count(original) == 1
path.write_text(source.replace(anchor, setup + anchor).replace(original, replacement))
PY
results=0
for mode in fresh; do
  python "$tempdir/prepare.py" | tee "$tempdir/$mode-clock.json"
  readarray -t settings < <(python -c 'import json,sys; from pathlib import Path; p=Path(sys.argv[1]); c=json.loads((p/"host.json").read_text()); print(c["email"], c["password"], sep="\n")' "$tempdir")
  export QB_PERF_EMAIL="${settings[0]}" QB_PERF_PASSWORD="${settings[1]}"
  clock="$(python -c 'import json,sys; print(json.load(open(sys.argv[1]))["clock_error_bound_ms"])' "$tempdir/$mode-clock.json")"
  echo "Acceptance begin $mode $(date -u +%FT%TZ)"
  run_rc=0
  QB_HTTP_CONNECTION_MODE="$mode" python tools/perf/quiz_load.py --origin https://quizblast-perf-a7feda3.onrender.com --isolated-test-confirmed --clocks-synchronized --clock-error-ms "$clock" --players 100 --questions 10 --seconds 15 --reconnect-players 20 --reconnect-mode abort | tee "$tempdir/$mode.jsonl" || run_rc=$?
  echo "Acceptance end $mode $(date -u +%FT%TZ) code=$run_rc"
  python "$tempdir/prepare.py" | tee "$tempdir/$mode-postclock.json"
  diag_rc=0
  python - "$tempdir" "$mode" <<'PY' || diag_rc=$?
import json
import sys
from pathlib import Path

root, mode = Path(sys.argv[1]), sys.argv[2]
records = [json.loads(line) for line in (root / f'{mode}.jsonl').read_text().splitlines() if line.startswith('{')]
http = [record for record in records if 'http_operation' in record]
if len(http) != 35 or any(record['server_elapsed_ms'] is None for record in http):
    raise SystemExit(f'{mode}: incomplete timing coverage ({len(http)} requests)')
reused = sum(record['connection_reused'] for record in http)
if (mode == 'fresh' and reused != 0) or (mode == 'reuse' and reused == 0):
    raise SystemExit(f'{mode}: invalid connection treatment ({reused} reused)')
summary = next(record for record in records if 'question_delivery_p95_ms_estimate' in record)
bound = max(json.loads((root / f'{mode}-{suffix}.json').read_text())['clock_error_bound_ms']
            for suffix in ('clock', 'postclock'))
upper = round(summary['question_delivery_p95_ms_estimate'] + bound, 2)
print(json.dumps({'mode': mode, 'http_samples': len(http), 'reused_connections': reused,
                  'clock_adjusted_delivery_p95_ms': upper, **summary}))
if upper >= 1000:
    raise SystemExit(f'{mode}: post-run clock bound exceeds delivery threshold')
PY
  if [[ "$run_rc" -ne 0 || "$diag_rc" -ne 0 ]]; then results=1; fi
done
exit "$results"
