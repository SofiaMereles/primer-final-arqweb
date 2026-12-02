from search_svc.documents import document


class SearchCapture:
    def __init__(self, reader, bookstack_url):
        self.reader = reader
        self.bookstack_url = bookstack_url

    def changes(self, event, raw):
        page_id = event['payload']['page_id']
        if event['type'] == 'bookstack.page.deleted':
            return [{'operation': 'delete', 'entity_type': 'page', 'entity_id': page_id}]

        request_id = event['request_id']
        page = raw['related_item']
        # Usar el contenido del webhook si ya incluye los campos de la versión.
        fields = ('name', 'slug', 'book_id')
        content = ('html', 'raw_html', 'text', 'markdown')
        if not (all(page.get(field) is not None for field in fields)
                and any(page.get(field) is not None for field in content)):
            page = self.reader.detail('page', page_id, request_id)
        if page is None:
            raise RuntimeError('La versión de la página no está disponible')

        book = self.reader.detail('book', page['book_id'], request_id)
        if book is None:
            raise RuntimeError('El libro asociado a la página no está disponible')

        changes = []
        for kind, data in (('book', book), ('page', page)):
            doc = document(kind, data, book, self.bookstack_url)
            doc['source_at'] = doc['source_at'].isoformat()
            changes.append({
                'operation': 'upsert',
                'entity_type': kind,
                'entity_id': doc['entity_id'],
                'document': doc,
            })
        return changes
