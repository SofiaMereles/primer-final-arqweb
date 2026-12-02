import asyncio
import hmac
import json
import logging
import re
import time
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timezone
from uuid import UUID, uuid4
from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from audit_svc import telemetry
from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest, CONTENT_TYPE_LATEST
from starlette.exceptions import HTTPException
from .config import Settings
from .bookstack import Reader
from .documents import hit
from .store import Store
from .broker import Broker
from .rebuild import EventHistory, Rebuild


class JsonFormatter(logging.Formatter):
    def format(self, record):
        return json.dumps(dict(timestamp=datetime.now(timezone.utc).isoformat(), level=record.levelname.lower(),
                               service='search-svc', request_id=getattr(record, 'request_id', '-'),
                               message=record.getMessage(), **telemetry.log_fields(),
                               **{key: getattr(record, key) for key in ('error_type', 'attempt',
                                  'backoff_seconds', 'elapsed_seconds', 'in_flight', 'limit', 'rebuild_id')
                                  if hasattr(record, key)}))


LOG = logging.getLogger('search-svc')
if not LOG.handlers:
    import sys
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    LOG.addHandler(handler)
LOG.setLevel(logging.INFO)
LOG.propagate = False


def create_app(settings=None, store=None, broker=None, reader=None, rebuild=None):
    settings = settings or Settings()
    reader = reader or Reader(settings)
    store = store or Store(settings, reader)
    broker = broker or Broker(settings, store, reader)
    history_url = getattr(settings, 'event_history_url', 'disabled')
    if rebuild is None and history_url != 'disabled':
        rebuild = Rebuild(store, EventHistory(history_url, settings.event_history_key))
    registry = CollectorRegistry()
    if rebuild is not None:
        rebuild.register_metrics(registry)
    requests = Counter('http_requests_total', 'Peticiones HTTP por código', ['code'], registry=registry)
    latency = Histogram('http_request_duration_seconds', 'Duración de solicitudes HTTP', registry=registry)
    if isinstance(reader, Reader):
        Gauge('bookstack_calls_in_flight', 'Llamadas HTTP admitidas, incluidos reintentos', registry=registry).set_function(
            lambda: reader.snapshot()['in_flight'])
        Gauge('bookstack_calls_limit', 'Limite configurado de llamadas a BookStack', registry=registry).set_function(
            lambda: reader.snapshot()['limit'])
        Gauge('bookstack_circuit_state', 'Circuito: 0 cerrado, 1 abierto, 2 semiabierto', registry=registry).set_function(
            lambda: {'closed': 0, 'open': 1, 'half_open': 2}[reader.snapshot()['state']])

    @asynccontextmanager
    async def lifespan(app):
        if rebuild is None:
            task = asyncio.create_task(broker.run())
        else:
            await asyncio.to_thread(store.initialize)
            task = asyncio.create_task(rebuild.run())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    def error(request, status, code, message):
        return JSONResponse(status_code=status, content={'error': {'code': code, 'message': message,
                            'request_id': request.state.request_id}})

    @app.middleware('http')
    async def instrument(request, call_next):
        started = time.perf_counter()
        supplied = request.headers.get('X-Request-ID', '')
        request.state.request_id = supplied if re.fullmatch(r'[A-Za-z0-9._-]{1,128}', supplied) else uuid4().hex
        try:
            if request.url.path.startswith('/v2/') and not hmac.compare_digest(
                    request.headers.get('X-API-Key', '').encode(), settings.api_key.encode()):
                response = error(request, 401, 'unauthorized', 'Credencial ausente o inválida.')
            else:
                response = await call_next(request)
        except Exception as exc:
            LOG.error('request_failed', extra={'request_id': request.state.request_id, 'error_type': type(exc).__name__})
            response = error(request, 503, 'service_unavailable', 'El servicio o una dependencia no está disponible.')
        requests.labels(str(response.status_code)).inc()
        latency.observe(time.perf_counter() - started)
        response.headers['X-Request-ID'] = request.state.request_id
        LOG.info('http_request', extra={'request_id': request.state.request_id})
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return error(request, 400, 'invalid_request', 'Solicitud inválida.')

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        return error(request, exc.status_code, 'not_found' if exc.status_code == 404 else 'invalid_request',
                     'Recurso inexistente.' if exc.status_code == 404 else 'Solicitud inválida.')

    @app.get('/healthz')
    def health():
        return {'status': 'ok', 'service': 'search-svc'}

    @app.get('/readyz')
    async def ready(request: Request):
        try:
            await asyncio.to_thread(store.ping)
            if rebuild is None:
                await broker.ping()
        except Exception:
            return error(request, 503, 'service_unavailable', 'El servicio o una dependencia no está disponible.')
        return {'status': 'ready', 'service': 'search-svc'}

    @app.get('/metrics')
    def metrics():
        return Response(generate_latest(registry), media_type=CONTENT_TYPE_LATEST)

    @app.get('/v2/search')
    def query(request: Request):
        params = request.query_params
        try:
            text = params.get('q', '').strip()
            entity_type = params.get('entity_type')
            limit, offset = int(params.get('limit', '20')), int(params.get('offset', '0'))
            if not text or len(text) > 200 or not 1 <= limit <= 100 or offset < 0:
                raise ValueError('Consulta invalida')
            if entity_type is not None and entity_type not in ('page', 'book'):
                raise ValueError('Tipo invalido')
        except (ValueError, TypeError):
            return error(request, 400, 'invalid_request', 'Solicitud inválida.')
        # La credencial de laboratorio tiene el alcance de la cuenta de lectura.
        # Se vuelve a comprobar visibilidad para no exponer una entrada obsoleta
        # si un contenido fue eliminado o sus permisos cambiaron desde el índice.
        if rebuild is not None and store.rebuilding_without_index():
            response = error(request, 503, 'index_rebuilding', 'El índice se está reconstruyendo.')
            response.headers['Retry-After'] = '1'
            return response
        matches = store.search(text, entity_type)
        visible = []
        for row in matches:
            if reader.detail(row['entity_type'], row['entity_id'], request.state.request_id) is not None:
                visible.append(hit(row))
        return dict(query=text, total=len(visible), limit=limit, offset=offset,
                    items=visible[offset:offset+limit])

    if rebuild is not None:
        @app.post('/v2/admin/search/rebuild')
        def start_rebuild(request: Request):
            rebuild_id = rebuild.start()
            if rebuild_id is None:
                return error(request, 409, 'rebuild_in_progress', 'Ya hay una reconstrucción en curso.')
            return JSONResponse(status_code=202, content={'rebuild_id': rebuild_id})

        @app.get('/v2/admin/search/rebuild/{id}')
        def rebuild_status(request: Request, id: UUID):
            status = rebuild.status(id)
            if status is None:
                return error(request, 404, 'not_found', 'Reconstrucción inexistente.')
            return jsonable_encoder(status)

        @app.get('/v2/admin/search/digest')
        def search_digest():
            return {'digest': rebuild.index_digest()}

    return app
