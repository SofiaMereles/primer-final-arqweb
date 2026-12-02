# E1 - Reconstrucción en la VM

**Fecha local:** 01/12/2026. **Nodo:** `arqweb@cna-node1`.
Las imágenes se construyeron desde el commit `58b39b1`.
BookStack estaba en `arqwebserver` y el historial en `cna_bridge`.

## Preparación

La cuenta de lectura vio 3 libros y 101 páginas en BookStack. La línea
base de 104 documentos ocupó las secuencias 48 a 152, incluido su
marcador de inicio. Después se editó **E1 Página 001** y se comprobó
que la búsqueda de `hallazgocna` devolvía esa página.

Se respaldó `search_db` y se comprobó que su catálogo incluyera los
datos de `search_documents`. Como el volumen de PostgreSQL es compartido,
la pérdida del índice se simuló eliminando solo las 104 filas de
`search_documents`. El historial y las bases de los demás servicios
quedaron disponibles.

## Resultados

| Escenario | Estado | Duración | Eventos aplicados |
|---|---|---:|---:|
| Reconstrucción normal | done | 1,833488 s | 105 |
| Interrupción y reemplazo del contenedor | running → done | 29,28986 s | 105 |

SHA-256 inicial y final en ambos escenarios:

    23c917f24ce3f203acfec65c7ec308806ffd2ded6cc19e2a3391795120f4deaf

En la prueba normal, `hallazgocna` volvió a encontrar **E1 Página 001**.
En el escenario de falla, un bloqueo de tabla permitió detener el trabajo
justo antes de publicar el índice. PostgreSQL confirmó la espera. Al
terminar el contenedor `e8277e9c92b5`, Swarm lo reemplazó por
`1d3cbc0585b6`. El contenedor nuevo completó el mismo trabajo,
`805b19a3-554d-438a-8e16-38b1016378eb`. La duración incluye la pausa y
el tiempo del reemplazo.

## Capturas

- [Estado inicial y búsqueda](EX-A-E1-01-antes.png)
- [Reconstrucción normal](EX-A-E1-03-reconstruccion-normal.png)
- [Recuperación tras la interrupción](EX-A-E1-04-recuperacion.png)
