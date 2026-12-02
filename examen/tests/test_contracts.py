import unittest
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator


class ContractTests(unittest.TestCase):
    def test_esquemas_de_respuesta(self):
        base = Path(__file__).resolve().parents[1] / 'contratos'
        for filename in ('events.openapi.yaml', 'search-rebuild.openapi.yaml'):
            with self.subTest(filename=filename):
                contract = yaml.safe_load((base / filename).read_text(encoding='utf-8'))
                self.assertEqual(contract['openapi'], '3.1.0')
                for operations in contract['paths'].values():
                    for operation in operations.values():
                        for response in operation['responses'].values():
                            if 'content' in response:
                                schema = response['content']['application/json']['schema']
                                Draft202012Validator.check_schema(schema)
