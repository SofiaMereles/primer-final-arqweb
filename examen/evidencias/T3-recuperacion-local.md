# T3 - Recuperación local tras una interrupción

En Windows con PostgreSQL 17 y el registro HTTP de event-bridge se inició
un trabajo con 200 documentos. Se terminó el proceso trabajador después
de leer el primer cambio reproducible y antes de publicar el índice.

- Durante la interrupción, el estado persistido siguió en running con el
  mismo rebuild_id. La búsqueda devolvió 503 JSON con Retry-After: 1.
- Un proceso nuevo recuperó el trabajo. Las búsquedas durante la
  recuperación devolvieron 503 o los 200 documentos completos.
- El estado final fue done con 200 eventos aplicados y el SHA-256 esperado.

Comando con PYTHONPATH y EXAMEN_PG_DSN configurados:

    python -m unittest discover -s examen/tests -p test_search_rebuild_db.py -v

Resultado local: T2 y T3 pasaron. Queda pendiente repetir el reinicio del
contenedor completo detrás de Nginx en Docker Compose.
