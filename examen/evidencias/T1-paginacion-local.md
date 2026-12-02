# T1 - Paginación del registro de eventos

Entorno local de Windows con PostgreSQL 17 y FastAPI TestClient.
El publicador real ejecutó el flujo con confirmaciones simuladas de NATS.
La prueba llama a event-bridge directamente. Nginx y NATS reales quedan pendientes de la prueba integral.

Comando: python -m unittest discover -s examen/tests -p test_event_pagination.py -v

Resultado observado:
Ran 1 test in 9.231s
OK
T1: páginas=[7, 7, 7, 7, 7, 7, 7, 1, 0], seq=1..50, total=50

## Verificación después de agregar la captura

La prueba de paginación pasó nuevamente con PostgreSQL 17. El historial
devolvió 50 secuencias consecutivas y conservó el cambio indexable de la
muestra. Los mensajes entregados al publicador conservaron el formato
anterior. También pasaron las 13 pruebas existentes de event-bridge y
las dos pruebas unitarias nuevas de captura.

La captura con BookStack real queda pendiente de verificación en la VM.
