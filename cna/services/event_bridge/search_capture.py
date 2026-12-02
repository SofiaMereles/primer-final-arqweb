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

        return [self.upsert('book', book, book), self.upsert('page', page, book)]

    def upsert(self, kind, data, book):
        doc = document(kind, data, book, self.bookstack_url)
        doc['source_at'] = doc['source_at'].isoformat()
        return {'operation': 'upsert', 'entity_type': kind, 'entity_id': doc['entity_id'], 'document': doc}

    def baseline(self, request_id):
        books = {}
        for row in self.reader.listing('books', request_id):
            book = self.reader.detail('book', row['id'], request_id)
            if book is None or book['id'] in books:
                raise ValueError('El catálogo de libros cambió durante la captura')
            books[book['id']] = book

        changes = [self.upsert('book', book, book) for book in books.values()]
        pages = set()
        for row in self.reader.listing('pages', request_id):
            page = self.reader.detail('page', row['id'], request_id)
            if page is None or page['book_id'] not in books or page['id'] in pages:
                raise ValueError('El catálogo de páginas cambió durante la captura')
            pages.add(page['id'])
            changes.append(self.upsert('page', page, books[page['book_id']]))
        return changes
