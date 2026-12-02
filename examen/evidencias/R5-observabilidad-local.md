# R5 - Métricas y logs de reconstrucción

La prueba local consultó /metrics antes y después de reconstruir
200 documentos. El desfase pasó de 201 posiciones del registro
(incluido el marcador de línea base) a cero. El histograma de duración
registró una reconstrucción terminada. Los logs JSON de inicio y fin
incluyeron el mismo rebuild_id que devolvió la API.

Con las dependencias, PYTHONPATH y EXAMEN_PG_DSN configurados, el comando:

    python -m unittest discover -s examen/tests -v

Resultado en Windows con PostgreSQL 17: 10 pruebas aprobadas.
