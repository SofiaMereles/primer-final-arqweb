# T1 - Paginación del registro de eventos

Entorno local de Windows con PostgreSQL 17 y FastAPI TestClient.
El publicador real ejecutó el flujo con confirmaciones simuladas de NATS.
La prueba llama a event-bridge directamente. Nginx y NATS reales quedan pendientes de la prueba integral.

Comando: python -m unittest discover -s examen/tests -p test_event_pagination.py -v

Resultado observado:
Ran 1 test in 9.231s
OK
T1: páginas=[7, 7, 7, 7, 7, 7, 7, 1, 0], seq=1..50, total=50
