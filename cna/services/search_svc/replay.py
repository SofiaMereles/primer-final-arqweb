"""Construye el índice de búsqueda a partir del historial de eventos."""

import hashlib
import json
from datetime import timezone

from .documents import clock


DOCUMENT_FIELDS = (
    'entity_type', 'entity_id', 'title', 'body', 'url',
    'book_id', 'book_title', 'source_at',
)


class Projection:
    def __init__(self):
        self.documents = {}
        self.versions = {}
        self.source_clocks = {}
        self.changed = set()
        self.events_applied = 0
        self.has_baseline = False

    def apply(self, event):
        """Aplica un cambio y conserva la secuencia de las entidades borradas."""
        if event.get('type') == 'search.baseline.started':
            self.documents.clear()
            self.versions.clear()
            self.source_clocks.clear()
            self.changed.clear()
            self.has_baseline = True
            return False

        changes = event.get('search_changes')
        if changes is None:
            return False

        seq = event['seq']
        applied = False
        for change in changes:
            key = (change['entity_type'], change['entity_id'])
            if seq <= self.versions.get(key, 0):
                continue

            raw_clock = (change.get('document') or {}).get('source_at') or event.get('occurred_at')
            source_at = clock(raw_clock) if raw_clock is not None else None
            previous = self.source_clocks.get(key)
            if previous is not None and source_at is not None and source_at < previous:
                continue

            if change['operation'] == 'delete':
                self.documents.pop(key, None)
            elif change['operation'] == 'upsert':
                doc = {field: change['document'][field] for field in DOCUMENT_FIELDS}
                if (doc['entity_type'], doc['entity_id']) != key:
                    raise ValueError('El documento no coincide con la entidad del evento')
                doc['source_at'] = clock(doc['source_at'])
                self.documents[key] = doc
            else:
                raise ValueError('Operacion de proyeccion desconocida')

            self.versions[key] = seq
            self.source_clocks[key] = source_at or previous
            self.changed.add(key)
            applied = True

        if applied:
            self.events_applied += 1
        return applied


def digest(documents):
    """Calcula el hash de los documentos ordenados por tipo e identificador."""
    rows = []
    for doc in sorted(documents, key=lambda row: (row['entity_type'], row['entity_id'])):
        values = {field: doc[field] for field in DOCUMENT_FIELDS}
        values['source_at'] = clock(values['source_at']).astimezone(timezone.utc).isoformat()
        rows.append(values)
    encoded = json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(encoded).hexdigest()
