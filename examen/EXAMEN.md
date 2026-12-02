# Primer Final de Arquitectura WEB

**Estudiante:** Sofia Mereles  
**Equipo de origen:** 03  
**Variante A:** Reconstrucción del índice por reproducción de eventos  
**Rama:** `Primer-Final-CNA`  
**Commit base del TP II:** `3d9aefbcc65c2a7bad04dfdaf4213e03469b6b6c`

## Ejecución local

Instalar las dependencias desde `cna/services/requirements.lock` en un
entorno de Python 3.13 y preparar una instancia PostgreSQL de prueba. El
rol de la prueba debe poder crear y borrar sus propios esquemas.

Desde la raíz, con el entorno virtual activo, en PowerShell:

```powershell
$env:PYTHONPATH = (Resolve-Path .\cna\services).Path
$env:EXAMEN_PG_DSN = '<DSN de la instancia de prueba>'
python -m unittest discover -s examen/tests -p test_event_pagination.py -v
python -m unittest discover -s examen/tests -p test_search_rebuild_db.py -v
```

No se requiere BookStack para las pruebas locales. La prueba de R2 abre
un puerto local aleatorio para llamar por HTTP al registro real. El flujo
de Docker Compose se describe abajo.

## Pruebas integrales y CI

En Linux con Docker Compose, OpenSSL y Make, instalar las dependencias
de Python y pytest 8.4.2. Desde la raíz ejecutar:

```bash
make examen-test
make examen-e2e
```

La prueba integral usa un proyecto Compose aislado con PostgreSQL,
NATS JetStream, event-bridge, search-svc, un catálogo simulado y el
gateway Nginx con un certificado temporal. El catálogo simulado permite
controlar la pausa durante una lectura; no se usa para reconstruir.
El script limpia solo el proyecto temporal que creó. Los resultados se
escriben en `resultados/`. GitHub Actions publica el artefacto
`resultados-examen` con JUnit, `verificacion.json` y los logs de Compose.

## Línea base para un catálogo existente

Usar una copia respaldada del entorno de [TP II](../cna/README.md) y
desplegar las imágenes actualizadas. El manifiesto usa el secreto externo
`cna_bridge_events_api_key`; configurar su valor en el entorno de
despliegue y compartirlo solo con el puente y el servicio de búsqueda.

Pausar las escrituras en BookStack y esperar que se publique todo lo que
queda en el outbox. Con el contenedor actualizado de `event-bridge` y
sus secretos montados, ejecutar desde el nodo que aloja el contenedor:

```bash
docker exec "$BRIDGE_CONTAINER" python -m event_bridge.search_baseline --escrituras-pausadas
```

El comando informa el primer y último `seq` y la cantidad de documentos.
Si el listado falla o hay publicaciones pendientes, no se guarda una
línea base parcial. Cuando termine, reanudar las escrituras en BookStack.
La ejecución inicial queda pendiente de probar en las VMs.

## Decisiones y limitaciones

La arquitectura se documenta en el [ADR-011](adr/ADR-011-event-store.md).
T1–T4 y la verificación de R5 pasaron localmente y en GitHub Actions.
[La ejecución del commit 58b39b1](https://github.com/SofiaMereles/primer-final-arqweb/actions/runs/46786900353)
incluye JUnit y verificacion.json en el artefacto resultados-examen.
El [resultado de E1](evidencias/EX-A-E1-resumen.md) documenta ambas
reconstrucciones con 104 entidades de BookStack. Se vació la tabla del
índice porque PostgreSQL comparte su volumen con otros servicios.
