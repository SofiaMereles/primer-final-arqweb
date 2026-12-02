import multiprocessing
import os
import tempfile
import socket
import threading
import time
from pathlib import Path
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import psycopg
import uvicorn
from fastapi.testclient import TestClient
from psycopg import sql

from event_bridge.app import create_app as create_bridge
from event_bridge.store import Store as BridgeStore
from search_svc.app import create_app
from search_svc.rebuild import EventHistory, Rebuild
from search_svc.replay import digest
from search_svc.store import Store
from test_search_replay import doc, event


def run_rebuild(conninfo, schema, history_url, marker=None):
    settings = SimpleNamespace(connection_args=lambda: {
        'conninfo': conninfo, 'options': f'-c search_path={schema}',
    })
    history = EventHistory(history_url, 'historial-test')
    if marker is not None:
        real_history = history

        def stop_during_read(after):
            for event in real_history.events(after):
                yield event
                if event.get('search_changes'):
                    Path(marker).touch()
                    # El proceso padre termina el trabajador en este punto.
                    time.sleep(60)

        history = SimpleNamespace(events=stop_during_read)
    Rebuild(Store(settings, None), history).process_next()


class RebuildDatabaseTests(unittest.TestCase):
    def setUp(self):
        dsn = os.environ['EXAMEN_PG_DSN']
        schema = sql.Identifier('examen_' + uuid4().hex)
        self.dsn, self.schema = dsn, schema.as_string()
        with psycopg.connect(dsn, autocommit=True) as conn:
            conn.execute(sql.SQL('CREATE SCHEMA {}').format(schema))
            self.addCleanup(self.drop_schema, dsn, schema)

        settings = SimpleNamespace(
            api_key='examen-test', connection_args=lambda: {
                'conninfo': dsn, 'options': f'-c search_path={schema.as_string()}',
            },
        )
        reader = Mock()
        store = Store(settings, reader)
        store.initialize()
        bridge_settings = SimpleNamespace(
            api_key='historial-test', connection_args=settings.connection_args,
            contract_dir=Path(__file__).resolve().parents[2] / 'cna' / 'contracts',
        )
        bridge = BridgeStore(bridge_settings)
        bridge.initialize()
        changes = [event(seq, seq)['search_changes'][0] for seq in range(1, 201)]
        self.assertEqual(bridge.append_search_baseline(changes, 't2')['documents'], 200)
        with self.assertRaisesRegex(ValueError, 'Ya existe'):
            bridge.append_search_baseline(changes, 't2-segundo-intento')
        url = self.start_history_server(create_bridge(bridge_settings, bridge, Mock()))
        history = EventHistory(url, bridge_settings.api_key)
        headers = {'X-API-Key': settings.api_key}
        rebuild = Rebuild(store, history)
        app = create_app(settings, store, Mock(), reader, rebuild)
        client = TestClient(app)
        self.addCleanup(client.close)

        self.store, self.rebuild, self.history, self.reader = store, rebuild, history, reader
        self.client, self.headers = client, headers
        self.history_url = url

    def test_reconstruye_200_eventos_con_las_rutas_del_servicio(self):
        store, rebuild, history, reader = self.store, self.rebuild, self.history, self.reader
        client, headers = self.client, self.headers
        with store.connect() as conn:
            from search_svc.documents import clock
            for seq in range(1, 201):
                document = doc(seq)
                store.put(conn, {**document, 'source_at': clock(document['source_at'])})
        original = client.get('/v2/admin/search/digest', headers=headers).json()['digest']
        self.assertEqual(original, digest(doc(seq) for seq in range(1, 201)))
        with store.connect() as conn:
            conn.execute('DELETE FROM search_documents')
        self.assertNotEqual(rebuild.index_digest(), original)

        response = client.post('/v2/admin/search/rebuild', headers=headers)
        self.assertEqual(response.status_code, 202)
        rebuild_id = response.json()['rebuild_id']
        url = f'/v2/admin/search/rebuild/{rebuild_id}'
        self.assertEqual(client.get(url, headers=headers).json()['status'], 'running')
        self.assertEqual(client.post('/v2/admin/search/rebuild', headers=headers).status_code, 409)

        Rebuild(store, history).process_next()
        result = client.get(url, headers=headers).json()
        self.assertEqual(result['status'], 'done')
        self.assertEqual(result['events_applied'], 200)
        self.assertGreaterEqual(result['duration_seconds'], 0)
        self.assertEqual(client.get('/v2/admin/search/digest', headers=headers).json()['digest'], original)
        reader.assert_not_called()
        reader.detail.assert_not_called()
        print(f'Reconstrucción local: 200 eventos, digest original y final={original}')

    def test_reanuda_el_mismo_trabajo_tras_terminar_el_proceso(self):
        client, headers = self.client, self.headers
        self.reader.detail.return_value = {'id': 1}
        response = client.post('/v2/admin/search/rebuild', headers=headers)
        self.assertEqual(response.status_code, 202)
        rebuild_id = response.json()['rebuild_id']
        status_url = f'/v2/admin/search/rebuild/{rebuild_id}'
        context = multiprocessing.get_context('spawn')
        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / 'leyendo'
            interrupted = context.Process(target=run_rebuild,
                                          args=(self.dsn, self.schema, self.history_url, str(marker)))
            interrupted.start()
            try:
                deadline = time.monotonic() + 15
                while not marker.exists() and interrupted.is_alive() and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertTrue(marker.exists(), 'El trabajador no alcanzó el punto de interrupción')
                self.assert_search_unavailable()
            finally:
                if interrupted.is_alive():
                    interrupted.terminate()
                interrupted.join(timeout=5)
            self.assertFalse(interrupted.is_alive())

            self.assertEqual(client.get(status_url, headers=headers).json()['status'], 'running')
            self.assert_search_unavailable()
            resumed = context.Process(target=run_rebuild, args=(self.dsn, self.schema, self.history_url))
            resumed.start()
            try:
                deadline = time.monotonic() + 20
                while resumed.is_alive() and time.monotonic() < deadline:
                    result = client.get('/v2/search?q=texto', headers=headers)
                    if result.status_code == 503:
                        self.assertEqual(result.headers['Retry-After'], '1')
                    else:
                        self.assertEqual(result.status_code, 200)
                        self.assertEqual(result.json()['total'], 200)
                    resumed.join(timeout=0.1)
                self.assertEqual(resumed.exitcode, 0)
            finally:
                if resumed.is_alive():
                    resumed.terminate()
                    resumed.join(timeout=5)

        state = client.get(status_url, headers=headers).json()
        self.assertEqual(state['rebuild_id'], rebuild_id)
        self.assertEqual(state['status'], 'done')
        self.assertEqual(state['events_applied'], 200)
        result = client.get('/v2/search?q=texto', headers=headers)
        self.assertEqual((result.status_code, result.json()['total']), (200, 200))
        self.assertEqual(self.rebuild.index_digest(), digest(doc(seq) for seq in range(1, 201)))
        print('Recuperación local: mismo rebuild_id, 503 durante el trabajo y 200 documentos al finalizar')

    def assert_search_unavailable(self):
        response = self.client.get('/v2/search?q=texto', headers=self.headers)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.headers['Retry-After'], '1')
        self.assertEqual(response.json()['error']['code'], 'index_rebuilding')

    def start_history_server(self, app):
        listener = socket.socket()
        self.addCleanup(listener.close)
        listener.bind(('127.0.0.1', 0))
        url = f'http://127.0.0.1:{listener.getsockname()[1]}'
        server = uvicorn.Server(uvicorn.Config(app, lifespan='off', log_level='error'))
        thread = threading.Thread(target=server.run, kwargs={'sockets': [listener]}, daemon=True)

        def stop():
            server.should_exit = True
            thread.join(timeout=5)

        self.addCleanup(stop)
        thread.start()
        deadline = time.monotonic() + 5
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(server.started, 'No inició el servidor HTTP del historial')
        return url

    @staticmethod
    def drop_schema(dsn, schema):
        with psycopg.connect(dsn, autocommit=True) as conn:
            conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(schema))
