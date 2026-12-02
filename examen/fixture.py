"""Simula el catálogo de lectura y permite pausar una página del historial."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen

paused = threading.Event()
reached = threading.Event()


class Handler(BaseHTTPRequestHandler):
    def respond(self, data, status=200):
        self.send_bytes(json.dumps(data).encode('utf-8'), status)

    def send_bytes(self, data, status):
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_POST(self):
        if self.path == '/control/pause':
            reached.clear()
            paused.set()
        elif self.path == '/control/resume':
            paused.clear()
        else:
            return self.respond({}, 404)
        self.respond({'paused': paused.is_set()})

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == '/control/status':
            return self.respond({'reached': reached.is_set()})
        if url.path == '/history/v2/events':
            if paused.is_set() and int(parse_qs(url.query).get('after_seq', ['0'])[0]) == 100:
                reached.set()
                # Nunca dejar una petición bloqueada tras terminar la prueba.
                for _ in range(100):
                    if not paused.is_set():
                        break
                    threading.Event().wait(0.08)
            try:
                request = Request('http://bridge:8000/v2/events?' + url.query,
                                  headers={'X-API-Key': self.headers.get('X-API-Key', '')})
                with urlopen(request, timeout=4) as response:
                    return self.send_bytes(response.read(), response.status)
            except OSError:
                return self.respond({'error': 'Historial no disponible'}, 503)
        parts = url.path.split('/')
        if len(parts) == 4 and parts[1] == 'api' and parts[2] in ('pages', 'books') and parts[3].isdigit():
            return self.respond({'id': int(parts[3])})
        self.respond({}, 404)


ThreadingHTTPServer(('0.0.0.0', 8000), Handler).serve_forever()
