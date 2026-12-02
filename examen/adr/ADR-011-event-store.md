# ADR-011 — Event store y reconstrucción de proyecciones

**Estado.** Implementado. R1–R5 pasaron en CI y la reconstrucción normal y la recuperación se comprobaron en las VMs.

## Contexto

El TP II normaliza los webhooks de BookStack y publica eventos de páginas en NATS JetStream. El consumidor de búsqueda consulta BookStack para completar cada documento y, además, carga libros y páginas durante la reconciliación. Si se pierde el índice, los sobres históricos con solo un identificador no contienen el texto ni los metadatos necesarios para reconstruirlo.

## Decisión

**Registro y retención.** Guardar los sobres en PostgreSQL, en la base de `event-bridge`, separada del almacenamiento de búsqueda. Tras la confirmación de JetStream, la transacción que marca el outbox como enviado agrega el sobre a `bridge_event_log`. El bloqueo serializa la asignación de `seq` y el identificador único evita duplicados en el registro. La API entrega ventanas ordenadas mediante un cursor exclusivo. Durante el examen se conserva el historial completo sin purga automática. Una purga futura exige definir primero una línea base recuperable.

**Datos reproducibles.** Antes de activar la reconstrucción, generar una línea base con las entidades ya indexadas, incluidos libros y páginas, y registrarla como eventos. Las altas y ediciones posteriores deben conservar la representación indexable de la versión capturada: tipo e ID, título, texto plano, URL, datos del libro y fecha o revisión de origen. Las bajas guardan la identidad y la marca de borrado. Se reutilizará la normalización de documentos del TP II. Si para capturar un documento se requiere leer BookStack, esa lectura ocurre antes de guardar el evento reproducible. La reconstrucción lee únicamente del registro.

La línea base debe capturarse con las escrituras de origen pausadas hasta terminar o con un mecanismo que ordene explícitamente la captura y los cambios concurrentes. Los sobres históricos que solo tienen un ID se conservan por trazabilidad. La reconstrucción lee el registro desde el cursor cero. Al llegar al marcador de línea base, reinicia la proyección en memoria y aplica los documentos de esa captura y los cambios posteriores. Los sobres antiguos sin documentos indexables se omiten.

**Proyección y recuperación.** PostgreSQL conserva el identificador y el estado del trabajo. El reconstructor arma la proyección en memoria. Si el proceso se interrumpe, el trabajador nuevo vuelve a leer el registro con el mismo identificador. La secuencia y la fecha de origen evitan que duplicados y versiones atrasadas cambien la proyección. La versión aplicada se conserva incluso en las bajas.

Durante el cierre, el reconstructor toma el mismo bloqueo transaccional que usa la actualización en vivo, lee los eventos que llegaron entretanto y reemplaza las filas del índice. Las filas, el cursor y el estado `done` se confirman en la misma transacción. La actualización en vivo sigue desde ese cursor. Durante el trabajo se sirve el índice activo si conserva documentos o se devuelve `503` JSON con `Retry-After`. Si falla la publicación, se revierte la transacción y el trabajo queda en `failed`.

## Alternativa descartada

Reproducir el historial únicamente desde JetStream. El broker resuelve la entrega y los reintentos, pero su política de retención puede eliminar mensajes. Tampoco convierte un sobre con solo un ID en un documento indexable. El registro durable permite controlar la retención y mantener un cursor de reproducción propio.

## Consecuencias

- El registro crece con el tráfico. Guardar texto indexable aumenta el uso de disco y exige proteger el acceso de lectura al historial.
- El bloqueo de asignación de secuencias serializa las escrituras. Si el proceso cae entre la confirmación de NATS y el commit local, el outbox reintenta. La deduplicación del broker tiene una ventana finita.
- La línea base recupera el estado capturado en ese momento. Las versiones históricas ausentes no se pueden reconstruir.
- Hacer el trabajo de nuevo tras un reinicio simplifica la recuperación, pero aumenta el tiempo para índices grandes. La proyección temporal aumenta el uso de memoria. El reemplazo final escribe toda la proyección en una transacción.

Ver [diagrama de reconstrucción](../diagramas/reconstruccion-indice.mmd).
