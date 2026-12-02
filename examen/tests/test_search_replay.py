import unittest
from search_svc.replay import Projection, digest


def doc(entity_id, title=None):
    return {
        'entity_type': 'page',
        'entity_id': entity_id,
        'title': title or f'Página {entity_id}',
        'body': 'Texto indexable',
        'url': f'https://bookstack.local/books/demo/page/{entity_id}',
        'book_id': 1,
        'book_title': 'Demo',
        'source_at': '2026-12-01T15:00:00Z',
    }


def event(seq, entity_id, title=None, operation='upsert'):
    change = {'entity_type': 'page', 'entity_id': entity_id, 'operation': operation}
    if operation == 'upsert':
        change['document'] = doc(entity_id, title)
    return {'seq': seq, 'search_changes': [change]}


class ReplayTests(unittest.TestCase):
    def test_200_events_reproduce_the_expected_digest(self):
        original = [doc(entity_id) for entity_id in range(1, 201)]
        projection = Projection()
        for seq in range(1, 201):
            self.assertTrue(projection.apply(event(seq, seq)))

        self.assertEqual(len(projection.documents), 200)
        self.assertEqual(projection.events_applied, 200)
        self.assertEqual(digest(reversed(original)), digest(projection.documents.values()))

    def test_new_live_edit_wins_and_repeated_event_is_ignored(self):
        projection = Projection()
        first = event(1, 3, 'Antes')
        latest = event(3, 3, 'Nueva edición')
        projection.apply(first)
        projection.apply(latest)
        self.assertFalse(projection.apply(latest))
        self.assertFalse(projection.apply(event(2, 3, 'Edición atrasada')))
        self.assertEqual(projection.documents[('page', 3)]['title'], 'Nueva edición')

    def test_delete_keeps_sequence_to_prevent_resurrection(self):
        projection = Projection()
        projection.apply(event(2, 3, operation='delete'))
        self.assertFalse(projection.apply(event(1, 3)))
        self.assertFalse(projection.documents)
        self.assertEqual(projection.versions[('page', 3)], 2)

    def test_legacy_event_is_skipped_and_dates_hash_consistently(self):
        self.assertFalse(Projection().apply({'seq': 1, 'payload': {'page_id': 1}}))
        document = doc(1)
        parsed = {**document, 'source_at': '2026-12-01T12:00:00-03:00'}
        self.assertEqual(digest([document]), digest([parsed]))
