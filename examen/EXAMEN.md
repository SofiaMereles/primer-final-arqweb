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
del examen con Docker Compose, el Makefile y el CI quedan pendientes.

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
T1 y la reconstrucción de 200 documentos pasaron localmente. Falta
verificar el gateway en el despliegue, completar las pruebas de reinicio y
consistencia en vivo, exponer las métricas y producir la evidencia E1.
