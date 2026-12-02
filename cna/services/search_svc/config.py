from pathlib import Path
import math
from audit_svc.config import Settings as BaseSettings, value


class Settings(BaseSettings):
    def __init__(self):
        super().__init__()
        self.pg_database = value('PGDATABASE', 'search_db')
        self.pg_user = value('PGUSER', 'search_owner')
        self.bookstack_url = value('BOOKSTACK_URL', 'https://bookstack.local').rstrip('/')
        self.bookstack_token = value('BOOKSTACK_TOKEN')
        self.bookstack_ca = Path(value('BOOKSTACK_CA_FILE'))
        self.api_timeout = float(value('BOOKSTACK_TIMEOUT', '4'))
        self.api_max_attempts = int(value('BOOKSTACK_MAX_ATTEMPTS', '3'))
        self.api_backoff_seconds = float(value('BOOKSTACK_BACKOFF_SECONDS', '0.5'))
        self.api_concurrency = int(value('BOOKSTACK_MAX_CONCURRENT', '2'))
        self.circuit_failures = int(value('BOOKSTACK_CIRCUIT_FAILURES', '2'))
        self.circuit_reset_seconds = float(value('BOOKSTACK_CIRCUIT_RESET_SECONDS', '10'))
        self.page_size = int(value('BOOKSTACK_PAGE_SIZE', '100'))
        self.event_history_url = value('EVENT_HISTORY_URL', 'disabled')
        if self.event_history_url != 'disabled':
            self.event_history_key = value('EVENT_HISTORY_KEY')
        self.reconcile_seconds = float(value('RECONCILE_SECONDS', '60'))
        if not 1 <= self.page_size <= 100 or self.reconcile_seconds < 10:
            raise ValueError('Paginacion o intervalo invalido')
        if (not math.isfinite(self.api_timeout) or not .1 <= self.api_timeout <= 30
                or not 1 <= self.api_max_attempts <= 5
                or not math.isfinite(self.api_backoff_seconds) or not .1 <= self.api_backoff_seconds <= 5
                or not 1 <= self.api_concurrency <= 8 or not 1 <= self.circuit_failures <= 10
                or not math.isfinite(self.circuit_reset_seconds) or not 1 <= self.circuit_reset_seconds <= 60):
            raise ValueError('Limites HTTP o circuito invalidos')
