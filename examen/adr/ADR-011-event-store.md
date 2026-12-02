# ADR-011 — Event store y reconstrucción de proyecciones

**Estado.** Decisión de diseño. El registro paginado, la captura de documentos y la reconstrucción se verificaron localmente. La recuperación en contenedor y el despliegue en las VMs siguen pendientes.

## Contexto

El TP II normaliza los webhooks de BookStack y publica eventos de páginas en NATS JetStream. El consumidor de búsqueda consulta BookStack para completar cada documento y, además, carga libros y páginas durante la reconciliación. Si se pierde el índice, los sobres históricos con solo un identificador no contienen el texto ni los metadatos necesarios para reconstruirlo.

## Decisión

**Registro y retención.** Guardar los sobres en PostgreSQL, en la base de `event-bridge`, separada del almacenamiento de búsqueda. Tras la confirmación de JetStream, la transacción que marca el outbox como enviado agrega el sobre a `bridge_event_log`. El bloqueo serializa la asignación de `seq` y el identificador único evita duplicados en el registro. La API entrega ventanas ordenadas mediante un cursor exclusivo. Durante el examen se conserva el historial completo sin purga automática. Una purga futura exige definir primero una línea base recuperable.

**Datos reproducibles.** Antes de activar la reconstrucción, generar una línea base con las entidades ya indexadas, incluidos libros y páginas, y registrarla como eventos. Las altas y ediciones posteriores deben conservar la representación indexable de la versión capturada: tipo e ID, título, texto plano, URL, datos del libro y fecha o revisión de origen. Las bajas guardan la identidad y la marca de borrado. Se reutilizará la normalización de documentos del TP II. Si para capturar un documento se requiere leer BookStack, esa lectura ocurre antes de guardar el evento reproducible. La reconstrucción lee únicamente del registro.

La línea base debe capturarse con las escrituras de origen pausadas hasta terminar o con un mecanismo que ordene explícitamente la captura y los cambios concurrentes. Los sobres históricos que solo tienen un ID se conservan por trazabilidad. El punto de inicio de la reconstrucción tiene que identificar la línea base y los eventos reproducibles posteriores, ya que esos sobres antiguos no permiten recuperar versiones anteriores que nunca se guardaron.

**Proyección y recuperación.** Persistir el identificador del trabajo y su estado. Construir un índice temporal que se pueda descartar y rehacer con el mismo identificador si se interrumpe el servicio. Aplicar los eventos por `seq` y conservar por entidad el mayor `seq` aplicado, incluso para borrados. Los reenvíos conservan su identidad y su secuencia original. Durante la puesta al día y el intercambio, coordinar al consumidor en vivo y al reconstructor para que los eventos por encima del punto de corte continúen en el índice nuevo. Publicar el índice completo con un intercambio atómico. Mientras tanto, servir el índice anterior si existe, o devolver `503` JSON con `Retry-After`.

## Alternativa descartada

Reproducir el historial únicamente desde JetStream. El broker resuelve la entrega y los reintentos, pero su política de retención puede eliminar mensajes. Tampoco convierte un sobre con solo un ID en un documento indexable. El registro durable permite controlar la retención y mantener un cursor de reproducción propio.

## Consecuencias

- El registro crece con el tráfico. Guardar texto indexable aumenta el uso de disco y exige proteger el acceso de lectura al historial.
- El bloqueo de asignación de secuencias serializa las escrituras. Si el proceso cae entre la confirmación de NATS y el commit local, el outbox reintenta. La deduplicación del broker tiene una ventana finita.
- La línea base recupera el estado capturado en ese momento. Las versiones históricas ausentes no se pueden reconstruir.
- Hacer el trabajo de nuevo tras un reinicio simplifica la recuperación, pero aumenta el tiempo para índices grandes. Mantener un índice temporal también aumenta el uso de disco mientras dura el trabajo.

Ver [diagrama de reconstrucción](../diagramas/reconstruccion-indice.mmd).
