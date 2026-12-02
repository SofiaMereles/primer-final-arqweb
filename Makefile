PYTHON ?= python3
export PYTHONPATH := cna/services

.PHONY: examen-test examen-e2e

examen-test:
	mkdir -p resultados
	$(PYTHON) -m pytest -q --junitxml=resultados/unitarias.xml examen/tests/test_search_replay.py examen/tests/test_search_capture.py examen/tests/test_contracts.py

examen-e2e:
	PYTHON="$(PYTHON)" bash examen/ejecutar-e2e.sh
