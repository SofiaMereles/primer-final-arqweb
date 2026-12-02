# Pruebas unitarias de reproducción

Comando desde la raíz con cna/services en PYTHONPATH:

    python -m unittest discover -s examen/tests -p test_search_replay.py -v

Resultado local en Windows: cuatro pruebas, OK.

- 200 eventos sintéticos producen el mismo SHA-256 que el conjunto esperado.
- Un evento repetido y otro atrasado dejan intacta la última edición.
- Un evento atrasado no vuelve a crear una entidad borrada.
- Un sobre histórico sin cambios indexables se omite y un mismo instante se serializa igual en distintas zonas horarias.

Estas pruebas ejercitan el núcleo en memoria. T2 y T4 de la guía quedan pendientes de integración con el registro, el almacenamiento de búsqueda y las rutas HTTP.
