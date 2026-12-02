import json
import os
import ssl
import subprocess
import time
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from test_search_replay import doc

SEARCH = {'X-API-Key': 'busqueda-prueba'}
EVENTS = {'X-API-Key': 'historial-prueba'}
REBUILD = '/v2/admin/search/rebuild'
DIGEST = '/v2/admin/search/digest'
COMPOSE = ['docker', 'compose', '-f', 'examen/compose.yml']
PYTHON_BRIDGE = """
import json, sys
from event_bridge.config import Settings
from event_bridge.store import Store
store = Store(Settings())
input_data = json.load(sys.stdin)
if 'baseline' in input_data:
    result = store.append_search_baseline(input_data['baseline'], 'e2e-baseline')
else:
    result = [store.accept(entry['fingerprint'], entry['event'], {}, search_changes=entry.get('changes'))
              for entry in input_data['publications']]
print(json.dumps(result))
"""
CLEAR_INDEX = """
from search_svc.config import Settings
from search_svc.store import Store
with Store(Settings(), None).connect() as conn:
    conn.execute('DELETE FROM search_documents')
"""


def compose(*args, data=None):
    return subprocess.run([*COMPOSE, *args], input=data, text=True, encoding='utf-8',
                          capture_output=True, check=True, timeout=60).stdout


def bridge(data):
    return json.loads(compose('exec', '-T', 'bridge', 'python', '-c', PYTHON_BRIDGE, data=json.dumps(data)))


def wait_for(predicate, seconds=25):
    deadline = time.monotonic() + seconds
    last_error = None
    while time.monotonic() < deadline:
        try:
            value = predicate()
            if value:
                return value
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            last_error = exc
        time.sleep(0.1)
    pytest.fail(f'Se agotó la espera de la condición: {last_error}')


def publication(name, page_id, source_at='2026-12-01T15:00:00Z', title=None):
    envelope = {'event_id': str(uuid4()), 'request_id': name, 'version': '1.0',
                'type': 'bookstack.page.updated', 'occurred_at': source_at,
                'payload': {'page_id': page_id, 'actor': {'id': 1, 'name': 'prueba'}}}
    result = {'fingerprint': name, 'event': envelope}
    if title:
        document = {**doc(page_id, title), 'source_at': source_at}
        result['changes'] = [{'operation': 'upsert', 'entity_type': 'page', 'entity_id': page_id,
                              'document': document}]
    return result


def latest(api):
    return api.get('/v2/events', headers=EVENTS, params={'limit': 1}).raise_for_status().json()['latest_seq']


def start(api):
    response = api.post(REBUILD, headers=SEARCH)
    assert response.status_code == 202, response.text
    return response.json()['rebuild_id']


def status(api, job):
    return api.get(f'{REBUILD}/{job}', headers=SEARCH).raise_for_status().json()


def done(api, job):
    def finished():
        current = status(api, job)
        assert current['status'] != 'failed', current
        return current if current['status'] == 'done' else None

    return wait_for(finished)


def index_hash(api):
    return api.get(DIGEST, headers=SEARCH).raise_for_status().json()['digest']


def search(api, query='texto'):
    return api.get('/v2/search', headers=SEARCH, params={'q': query})


@pytest.fixture(scope='module')
def services():
    cert = Path(os.environ['EXAMEN_RUNTIME']) / 'gateway.crt'
    context = ssl.create_default_context(cafile=str(cert))
    with httpx.Client(base_url=f"https://localhost:{os.environ['EXAMEN_GATEWAY_PORT']}",
                      verify=context, timeout=4, trust_env=False) as api, httpx.Client(
                          base_url=f"http://127.0.0.1:{os.environ['EXAMEN_FIXTURE_PORT']}",
                          timeout=4, trust_env=False,
                      ) as control:
        wait_for(lambda: api.get('/v2/events', headers=EVENTS).is_success)
        wait_for(lambda: api.get(DIGEST, headers=SEARCH).is_success)
        initial = [publication(f't1-{index}', index) for index in range(1, 51)]
        assert all(row['state'] == 'accepted' for row in bridge({'publications': initial}))
        wait_for(lambda: latest(api) == 50)
        yield api, control


@pytest.fixture(scope='module')
def baseline(services):
    api, control = services
    changes = [{'operation': 'upsert', 'entity_type': 'page', 'entity_id': index,
                'document': doc(index)} for index in range(1, 201)]
    assert bridge({'baseline': changes})['documents'] == 200
    wait_for(lambda: search(api).raise_for_status().json()['total'] == 200)
    return api, control


def test_t1_paginacion(services):
    api, _ = services
    cursor, sequences = 0, []
    while True:
        page = api.get('/v2/events', headers=EVENTS, params={'after_seq': cursor, 'limit': 7})
        data = page.raise_for_status().json()
        if not data['events']:
            assert data['next_after_seq'] == cursor
            break
        assert 0 < len(data['events']) <= 7
        sequences.extend(item['seq'] for item in data['events'])
        assert cursor < data['next_after_seq'] <= 50
        cursor = data['next_after_seq']
    assert sequences == list(range(1, 51))


def test_t2_reconstruccion(baseline):
    api, _ = baseline
    before = index_hash(api)
    compose('exec', '-T', 'search', 'python', '-c', CLEAR_INDEX)
    assert index_hash(api) != before
    result = done(api, start(api))
    assert result['events_applied'] == 200
    assert index_hash(api) == before


def test_t3_reinicio(baseline):
    api, control = baseline
    before = index_hash(api)
    compose('exec', '-T', 'search', 'python', '-c', CLEAR_INDEX)
    control.post('/control/pause').raise_for_status()
    try:
        job = start(api)
        wait_for(lambda: control.get('/control/status').json()['reached'], seconds=4)
        assert status(api, job)['status'] == 'running'
        during = search(api)
        assert during.status_code == 503
        assert during.headers['Retry-After'] == '1'
        assert 'error' in during.json()
        compose('restart', '-t', '0', 'search')
    finally:
        control.post('/control/resume').raise_for_status()

    def check():
        observed = search(api)
        if observed.status_code == 503:
            assert observed.headers['Retry-After'] == '1'
            return None
        assert observed.status_code == 200, observed.text
        assert observed.json()['total'] == 200
        return observed

    wait_for(check)
    assert done(api, job)['events_applied'] == 200
    assert index_hash(api) == before


def test_t4_consistencia(baseline):
    api, control = baseline
    initial = index_hash(api)
    edit = publication('t4-edicion', 1, '2026-12-01T16:00:00Z', 'Edicion novedosa')
    control.post('/control/pause').raise_for_status()
    try:
        job = start(api)
        wait_for(lambda: control.get('/control/status').json()['reached'], seconds=4)
        assert status(api, job)['status'] == 'running'
        assert bridge({'publications': [edit]})[0]['state'] == 'accepted'
        wait_for(lambda: latest(api) == 252, seconds=3)
    finally:
        control.post('/control/resume').raise_for_status()

    assert done(api, job)['events_applied'] == 201
    changed = index_hash(api)
    assert changed != initial
    assert search(api, 'novedosa').raise_for_status().json()['total'] == 1
    assert bridge({'publications': [edit]})[0]['state'] == 'duplicate'
    old = publication('t4-atrasado', 1, '2026-12-01T14:00:00Z', 'Edicion atrasada')
    assert bridge({'publications': [old]})[0]['state'] == 'accepted'
    wait_for(lambda: latest(api) == 253)
    assert done(api, start(api))['events_applied'] == 201
    assert index_hash(api) == changed


def test_r5_observabilidad(baseline):
    api, _ = baseline
    job = start(api)
    done(api, job)
    command = ['exec', '-T', 'search', 'python', '-c',
               "from urllib.request import urlopen; print(urlopen('http://127.0.0.1:8000/metrics').read().decode())"]
    metrics = compose(*command)
    assert 'search_index_lag_events 0.0' in metrics
    assert 'search_rebuild_duration_seconds_count' in metrics
    logs = compose('logs', '--no-log-prefix', 'search')
    messages = [json.loads(line) for line in logs.splitlines() if line.lstrip().startswith('{')]
    names = {row['message'] for row in messages if row.get('rebuild_id') == job}
    assert {'rebuild_started', 'rebuild_completed'} <= names
