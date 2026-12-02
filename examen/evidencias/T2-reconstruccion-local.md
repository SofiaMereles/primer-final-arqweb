# T2 - Reconstrucción local con PostgreSQL

La prueba de integración local cargó 200 documentos sintéticos, calculó
el digest inicial y eliminó las filas del índice. Después inició la
reconstrucción a través de la API de search-svc y comprobó que el trabajo
pasó de running a done con 200 eventos aplicados. La prueba verificó
también que la reconstrucción no llamó al lector de BookStack.

SHA-256 inicial y final:

    c8376688b39fcf3f62ee255c649c3eebb6c73f111058321d9fc8a1f0b5ee2730

Comando con las dependencias, PYTHONPATH y EXAMEN_PG_DSN configurados:

    python -m unittest discover -s examen/tests -p test_search_rebuild_db.py -v

Resultado local: una prueba aprobada con PostgreSQL 17. `search-svc`
recibió la solicitud por FastAPI TestClient y leyó **por HTTP real** una
línea base de 200 documentos desde `event-bridge` en loopback. La prueba
también verificó que un intento de registrar una segunda línea base se
rechaza. La ejecución detrás de Nginx, en Docker Compose y en las VMs
queda pendiente.
