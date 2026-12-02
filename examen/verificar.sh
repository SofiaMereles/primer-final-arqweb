#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p resultados
"${PYTHON:-python3}" - <<'PY'
import json
from pathlib import Path
from xml.etree import ElementTree

directory = Path('resultados')
report = directory / 'e2e.xml'
cases = {}
if report.is_file():
    cases = {case.get('name'): case for case in ElementTree.parse(report).iter('testcase')}
requirements = {
    'R1': 'test_t1_paginacion',
    'R2': 'test_t2_reconstruccion',
    'R3': 'test_t3_reinicio',
    'R4': 'test_t4_consistencia',
    'R5': 'test_r5_observabilidad',
}
results = []
for requirement, test in requirements.items():
    case = cases.get(test)
    if case is None:
        results.append(dict(id=requirement, resultado='falla', detalle=f'{test}: sin reporte'))
    else:
        failed = any(case.find(tag) is not None for tag in ('failure', 'error', 'skipped'))
        results.append(dict(id=requirement, resultado='falla' if failed else 'pasa', detalle=test))
(directory / 'verificacion.json').write_text(json.dumps(results, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
PY
