import asyncio
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import psycopg
import yaml
from jsonschema import Draft202012Validator
from fastapi.testclient import TestClient
from psycopg import sql

from event_bridge.app import create_app
from event_bridge.publisher import publish_pending
from event_bridge.store import Store


class EventPaginationTests(unittest.TestCase):
    def test_t1_paginates_50_published_events_without_gaps(self):
        contract_file = Path(__file__).resolve().parents[1] / "contratos/events.openapi.yaml"
        with contract_file.open(encoding="utf-8") as contract:
            operation = yaml.safe_load(contract)["paths"]["/v2/events"]["get"]
        validator = Draft202012Validator(
            operation["responses"]["200"]["content"]["application/json"]["schema"]
        )
        dsn = os.environ["EXAMEN_PG_DSN"]
        schema = sql.Identifier("examen_" + uuid4().hex)
        with psycopg.connect(dsn, autocommit=True) as admin:
            admin.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
            self.addCleanup(self.drop_schema, dsn, schema)
        settings = SimpleNamespace(
            connection_args=lambda: {
                "conninfo": dsn,
                "options": f"-c search_path={schema.as_string()}",
            },
            api_key="examen-test",
            contract_dir=Path(__file__).resolve().parents[2] / "cna" / "contracts",
        )
        store = Store(settings)
        store.initialize()
        published = []
        broker = SimpleNamespace(publish=AsyncMock())

        for index in range(51):
            event = {
                "event_id": str(uuid4()),
                "type": "bookstack.page.updated",
                "request_id": f"t1-{index}",
                "version": "1.0",
                "occurred_at": "2026-12-01T12:00:00Z",
                "payload": {"page_id": index + 1, "actor": {"id": 1, "name": "T1"}},
            }
            changes = [{"operation": "delete", "entity_type": "page", "entity_id": 1}]
            store.accept(event["request_id"], event, {}, search_changes=changes if index == 0 else None)
            if index < 50:
                published.append(event["event_id"])

        # Publicar cinco lotes de diez eventos y dejar el último pendiente.
        # Fijar el orden de creación para evitar empates de fecha.
        with store.connect() as conn:
            conn.execute("""
                UPDATE bridge_outbox SET created_at =
                    '2026-01-01'::timestamptz + make_interval(
                        secs => split_part(event->>'request_id', '-', 2)::int)
            """)
        for _ in range(5):
            self.assertEqual(asyncio.run(publish_pending(broker, store)), 10)
        self.assertEqual(broker.publish.await_count, 50)
        self.assertTrue(all(b"search_changes" not in call.args[1] for call in broker.publish.await_args_list))
        recorded = [row["event"] for row in store.events_after(0, 50)]
        enriched = [event for event in recorded if "search_changes" in event]
        self.assertEqual([event["event_id"] for event in enriched], [published[0]])
        self.assertEqual(enriched[0]["search_changes"], changes)
        store.sent(published[0])
        store.initialize()
        self.assertEqual(len(store.events_after(0, 100)), 50)

        client = TestClient(create_app(settings, store, broker))
        self.addCleanup(client.close)
        self.assertEqual(client.get("/v2/events").status_code, 401)
        headers = {"X-API-Key": settings.api_key}
        self.assertEqual(client.get("/v2/events?limit=0", headers=headers).status_code, 400)
        after = 0
        actual = []
        page_sizes = []
        while True:
            response = client.get(f"/v2/events?after_seq={after}&limit=7", headers=headers)
            self.assertEqual(response.status_code, 200)
            page = response.json()
            validator.validate(page)
            events = page["events"]
            page_sizes.append(len(events))
            if not events:
                self.assertEqual(page["next_after_seq"], after)
                break
            self.assertLessEqual(len(events), 7)
            self.assertGreater(page["next_after_seq"], after)
            self.assertEqual(page["next_after_seq"], events[-1]["seq"])
            actual.extend((event["seq"], event["event_id"]) for event in events)
            after = page["next_after_seq"]

        self.assertEqual([seq for seq, _ in actual], list(range(1, 51)))
        self.assertCountEqual([event_id for _, event_id in actual], published)
        self.assertEqual(page_sizes, [7, 7, 7, 7, 7, 7, 7, 1, 0])
        print(f"T1: páginas={page_sizes}, seq={actual[0][0]}..{actual[-1][0]}, total={len(actual)}")

    @staticmethod
    def drop_schema(dsn, schema):
        with psycopg.connect(dsn, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
