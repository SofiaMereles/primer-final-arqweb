from datetime import datetime, timezone
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

DDL = '''
CREATE TABLE IF NOT EXISTS bridge_inbox (
 fingerprint text PRIMARY KEY, event_id uuid UNIQUE NOT NULL,
 received_at timestamptz NOT NULL DEFAULT now(), raw_payload jsonb NOT NULL,
 event jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS bridge_outbox (
 event_id uuid PRIMARY KEY REFERENCES bridge_inbox(event_id),
 event jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
 sent_at timestamptz, lease_until timestamptz
);
CREATE INDEX IF NOT EXISTS bridge_pending ON bridge_outbox(created_at) WHERE sent_at IS NULL;
ALTER TABLE bridge_outbox ADD COLUMN IF NOT EXISTS traceparent text;
ALTER TABLE bridge_outbox ADD COLUMN IF NOT EXISTS search_changes jsonb;
CREATE TABLE IF NOT EXISTS bridge_event_log (
    seq bigint PRIMARY KEY CHECK (seq > 0),
    event_id uuid UNIQUE NOT NULL,
    event jsonb NOT NULL
);
LOCK TABLE bridge_event_log IN SHARE ROW EXCLUSIVE MODE;

INSERT INTO bridge_event_log (seq, event_id, event)
SELECT
    latest.seq + ROW_NUMBER() OVER (ORDER BY outbox.sent_at, outbox.event_id),
    outbox.event_id,
    CASE WHEN outbox.search_changes IS NULL THEN outbox.event
         ELSE outbox.event || jsonb_build_object('search_changes', outbox.search_changes)
    END
FROM bridge_outbox AS outbox
CROSS JOIN (
    SELECT COALESCE(MAX(seq), 0) AS seq
    FROM bridge_event_log
) AS latest
WHERE outbox.sent_at IS NOT NULL
  AND NOT EXISTS (
      SELECT 1
      FROM bridge_event_log AS recorded
      WHERE recorded.event_id = outbox.event_id
);
'''


class Store:
    def __init__(self, settings):
        self.settings = settings

    def connect(self):
        return psycopg.connect(**self.settings.connection_args(), row_factory=dict_row)

    def initialize(self):
        with self.connect() as conn:
            conn.execute(DDL)

    def ping(self):
        with self.connect() as conn:
            if not conn.execute("SELECT to_regclass('public.bridge_outbox') AS relation").fetchone()['relation']:
                raise RuntimeError('Inbox/outbox no inicializados')

    def find_event(self, fingerprint):
        with self.connect() as conn:
            existing = conn.execute(
                'SELECT event_id FROM bridge_inbox WHERE fingerprint = %s', (fingerprint,),
            ).fetchone()
        return str(existing['event_id']) if existing else None

    def accept(self, fingerprint, event, raw, traceparent=None, search_changes=None):
        with self.connect() as conn:
            inserted = conn.execute('''INSERT INTO bridge_inbox(fingerprint,event_id,raw_payload,event)
              VALUES (%s,%s,%s,%s) ON CONFLICT(fingerprint) DO NOTHING RETURNING event_id''',
              (fingerprint, event['event_id'], Jsonb(raw), Jsonb(event))).fetchone()
            if inserted:
                conn.execute(
                    '''INSERT INTO bridge_outbox(event_id,event,traceparent,search_changes)
                       VALUES (%s,%s,%s,%s)''',
                    (event['event_id'], Jsonb(event), traceparent,
                     Jsonb(search_changes) if search_changes is not None else None),
                )
                receipt = {'event_id': event['event_id'], 'state': 'accepted'}
            else:
                existing = conn.execute('SELECT event_id FROM bridge_inbox WHERE fingerprint=%s', (fingerprint,)).fetchone()
                receipt = {'event_id': str(existing['event_id']), 'state': 'duplicate'}
        # El 202 se devuelve solo despues del COMMIT de ambas tablas.
        return receipt

    def claim(self):
        with self.connect() as conn:
            return conn.execute('''UPDATE bridge_outbox SET lease_until=now()+interval '30 seconds'
              WHERE event_id IN (SELECT event_id FROM bridge_outbox
                WHERE sent_at IS NULL AND (lease_until IS NULL OR lease_until<now())
                ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 10)
              RETURNING event_id,event,traceparent''').fetchall()

    def sent(self, event_id):
        with self.connect() as conn:
            published = conn.execute(
                '''UPDATE bridge_outbox
                   SET sent_at = now(), lease_until = NULL
                   WHERE event_id = %s AND sent_at IS NULL
                   RETURNING event, search_changes''',
                (event_id,),
            ).fetchone()

            if published is None:
                return

            envelope = published['event']
            if published['search_changes'] is not None:
                envelope = {**envelope, 'search_changes': published['search_changes']}

            conn.execute(
                'LOCK TABLE bridge_event_log IN SHARE ROW EXCLUSIVE MODE'
            )
            conn.execute(
                '''INSERT INTO bridge_event_log (seq, event_id, event)
                   SELECT COALESCE(MAX(seq), 0) + 1, %s, %s
                   FROM bridge_event_log''',
                (event_id, Jsonb(envelope)),
            )

    def append_search_baseline(self, changes, request_id):
        # El operador pausa las escrituras en BookStack antes de tomar la línea base.
        with self.connect() as conn:
            conn.execute('LOCK TABLE bridge_outbox IN SHARE MODE')
            conn.execute('LOCK TABLE bridge_event_log IN SHARE ROW EXCLUSIVE MODE')
            if conn.execute("SELECT 1 FROM bridge_event_log WHERE event->>'type' = 'search.baseline.started'").fetchone():
                raise ValueError('Ya existe una línea base en el registro')
            if conn.execute('SELECT 1 FROM bridge_outbox WHERE sent_at IS NULL LIMIT 1').fetchone():
                raise ValueError('Hay publicaciones pendientes en el outbox')

            cursor = conn.execute('SELECT COALESCE(MAX(seq), 0) AS seq FROM bridge_event_log').fetchone()['seq']
            timestamp = datetime.now(timezone.utc).isoformat()
            entries = [('search.baseline.started', [])]
            entries.extend(('search.baseline.document', [change]) for change in changes)
            first_seq = cursor + 1
            rows = []
            for seq, (kind, records) in enumerate(entries, start=first_seq):
                event_id = str(uuid4())
                envelope = dict(event_id=event_id, type=kind, version='1.0', occurred_at=timestamp,
                                request_id=request_id, payload={}, search_changes=records)
                rows.append((seq, event_id, Jsonb(envelope)))
            with conn.cursor() as insert:
                insert.executemany('INSERT INTO bridge_event_log (seq, event_id, event) VALUES (%s,%s,%s)', rows)
        return {'first_seq': first_seq, 'last_seq': cursor + len(entries), 'documents': len(changes)}

    def latest_sequence(self):
        with self.connect() as conn:
            row = conn.execute('SELECT COALESCE(MAX(seq), 0) AS seq FROM bridge_event_log').fetchone()
            return row['seq']

    def events_after(self, after_seq, limit):
        with self.connect() as conn:
            return conn.execute(
                '''SELECT seq, event
                   FROM bridge_event_log
                   WHERE seq > %s
                   ORDER BY seq
                   LIMIT %s''',
                (after_seq, limit),
            ).fetchall()
