# T4 - Consistencia local del índice

La prueba usó PostgreSQL 17 y el registro HTTP de event-bridge con una
línea base de 200 documentos. Insertó una edición nueva después de que
empezó la lectura del historial y verificó que la versión nueva apareciera
en el índice al completar el trabajo.

Se volvió a enviar la misma edición y se recibió el estado duplicate.
Después se registró una edición anterior con una secuencia de publicación
más alta. El hash del índice y la versión aplicada no cambiaron. Una
segunda reconstrucción produjo el mismo SHA-256.

Comando con PYTHONPATH y EXAMEN_PG_DSN configurados:

    python -m unittest discover -s examen/tests -p test_search_rebuild_db.py -v

Resultado: T2, T3 y T4 pasaron localmente. La prueba usa cambios sintéticos
y registra sus confirmaciones mediante el almacén del puente. El recorrido
integral por NATS y Nginx queda pendiente.
