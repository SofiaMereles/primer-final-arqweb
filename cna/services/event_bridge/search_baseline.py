import argparse
import json
from uuid import uuid4

from search_svc.bookstack import Reader
from search_svc.config import Settings as ReaderSettings

from .config import Settings
from .search_capture import SearchCapture
from .store import Store


def main():
    parser = argparse.ArgumentParser(description='Captura una línea base del catálogo de BookStack.')
    parser.add_argument('--escrituras-pausadas', action='store_true',
                        help='Confirma que BookStack no recibe escrituras y que el outbox se drenó.')
    if not parser.parse_args().escrituras_pausadas:
        parser.error('Pausá las escrituras y esperá a que se publiquen los eventos pendientes.')

    settings = ReaderSettings()
    capture = SearchCapture(Reader(settings), settings.bookstack_url)
    store = Store(Settings())
    store.initialize()
    request_id = f'baseline-{uuid4().hex}'
    result = store.append_search_baseline(capture.baseline(request_id), request_id)
    print(json.dumps(result))


if __name__ == '__main__':
    main()
