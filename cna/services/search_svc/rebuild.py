import asyncio
import logging
from uuid import uuid4

import httpx

from .replay import Projection, digest

LOG = logging.getLogger('search-svc')


class EventHistory:
    def __init__(self, url, api_key):
        self.url = url.rstrip('/') + '/v2/events'
        self.api_key = api_key

    def events(self, after_seq):
        with httpx.Client(timeout=5, headers={'X-API-Key': self.api_key}, trust_env=False) as client:
            while True:
                response = client.get(self.url, params={'after_seq': after_seq, 'limit': 100})
                response.raise_for_status()
                page = response.json()
                rows, cursor = page['events'], page['next_after_seq']
                expected = range(after_seq + 1, after_seq + len(rows) + 1)
                if [row['seq'] for row in rows] != list(expected) or cursor != after_seq + len(rows):
                    raise ValueError('Secuencia incompleta en el historial')
                if not rows:
                    return
                yield from rows
                after_seq = cursor


class Rebuild:
    def __init__(self, store, history):
        self.store = store
        self.history = history

    def start(self):
        rebuild_id = uuid4()
        with self.store.connect() as conn:
            row = conn.execute(
                '''INSERT INTO search_rebuilds (rebuild_id) VALUES (%s)
                   ON CONFLICT DO NOTHING RETURNING rebuild_id''', (rebuild_id,),
            ).fetchone()
        return str(row['rebuild_id']) if row else None

    def status(self, rebuild_id):
        with self.store.connect() as conn:
            return conn.execute(
                '''SELECT rebuild_id, status, events_applied,
                          GREATEST(0, EXTRACT(EPOCH FROM (COALESCE(finished_at, now()) - started_at)))
                          ::double precision AS duration_seconds
                   FROM search_rebuilds WHERE rebuild_id = %s''', (rebuild_id,),
            ).fetchone()

    def index_digest(self):
        with self.store.connect() as conn:
            rows = conn.execute(
                '''SELECT entity_type, entity_id, title, body, url, book_id, book_title, source_at
                   FROM search_documents''',
            ).fetchall()
        return digest(rows)

    async def run(self):
        while True:
            try:
                await asyncio.to_thread(self.process_next)
            except Exception as exc:
                LOG.warning('rebuild_worker_unavailable', extra={'error_type': type(exc).__name__})
            await asyncio.sleep(1)

    def process_next(self):
        # El bloqueo de sesión se libera si el proceso se interrumpe.
        with self.store.connect() as worker:
            worker.autocommit = True
            if not worker.execute('SELECT pg_try_advisory_lock(81002) AS locked').fetchone()['locked']:
                return
            row = worker.execute(
                "SELECT rebuild_id FROM search_rebuilds WHERE status = 'running'",
            ).fetchone()
            if row is None:
                return
            rebuild_id = row['rebuild_id']
            try:
                self.rebuild(rebuild_id)
            except Exception as exc:
                worker.execute(
                    "UPDATE search_rebuilds SET status = 'failed', finished_at = clock_timestamp() WHERE rebuild_id = %s",
                    (rebuild_id,),
                )
                LOG.warning('rebuild_failed', extra={'rebuild_id': str(rebuild_id), 'error_type': type(exc).__name__})

    def rebuild(self, rebuild_id):
        LOG.info('rebuild_started', extra={'rebuild_id': str(rebuild_id)})
        projection = Projection()
        cursor = 0
        for event in self.history.events(cursor):
            projection.apply(event)
            cursor = event['seq']

        with self.store.connect() as conn:
            self.store.lock(conn)
            # Leer los cambios nuevos antes de publicar el índice completo.
            for event in self.history.events(cursor):
                projection.apply(event)
            if not projection.events_applied and not projection.has_baseline:
                raise ValueError('El historial no contiene eventos reproducibles')
            current = conn.execute('SELECT entity_type, entity_id FROM search_documents').fetchall()
            if not projection.has_baseline and any(
                (row['entity_type'], row['entity_id']) not in projection.versions for row in current
            ):
                raise ValueError('El historial todavía no cubre el índice activo')
            conn.execute('DELETE FROM search_documents')
            conn.execute('DELETE FROM search_versions')
            for doc in projection.documents.values():
                self.store.put(conn, doc)
            conn.execute(
                '''INSERT INTO search_state (id, reconciled_at) VALUES (1, now())
                   ON CONFLICT (id) DO UPDATE SET reconciled_at = EXCLUDED.reconciled_at''',
            )
            conn.execute(
                '''UPDATE search_rebuilds SET status = 'done', finished_at = clock_timestamp(), events_applied = %s
                   WHERE rebuild_id = %s''', (projection.events_applied, rebuild_id),
            )
        LOG.info('rebuild_completed', extra={'rebuild_id': str(rebuild_id)})
