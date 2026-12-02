import os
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


class RebuildDatabaseTests(unittest.TestCase):
    def test_reconstruye_200_eventos_con_las_rutas_del_servicio(self):
        dsn = os.environ['EXAMEN_PG_DSN']
        schema = sql.Identifier('examen_' + uuid4().hex)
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
