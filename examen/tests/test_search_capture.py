import unittest
from unittest.mock import Mock

from event_bridge.search_capture import SearchCapture


class CaptureTests(unittest.TestCase):
    def test_edicion_usa_el_contenido_del_webhook(self):
        reader = Mock()
        reader.detail.return_value = {'id': 2, 'slug': 'libro', 'name': 'Libro'}
        capture = SearchCapture(reader, 'https://bookstack.local')
        event = {'type': 'bookstack.page.updated', 'request_id': 'prueba', 'payload': {'page_id': 7}}
        raw = {'related_item': {'id': 7, 'book_id': 2, 'slug': 'pagina', 'name': 'Página',
                               'html': '<p>Contenido de esta versión</p>'}}

        book, page = capture.changes(event, raw)

        reader.detail.assert_called_once_with('book', 2, 'prueba')
        self.assertEqual(book['entity_id'], 2)
        self.assertEqual(page['document']['body'], 'Contenido de esta versión')

    def test_baja_solo_guarda_la_identidad(self):
        reader = Mock()
        capture = SearchCapture(reader, 'https://bookstack.local')

        self.assertEqual(capture.changes({'type': 'bookstack.page.deleted', 'payload': {'page_id': 7}}, {}),
                         [{'operation': 'delete', 'entity_type': 'page', 'entity_id': 7}])
        reader.detail.assert_not_called()
