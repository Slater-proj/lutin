"""The OpenAPI description (ADR 0054): made from the route table, so it can neither forget a route nor say another right."""

import json
import re
import unittest
from collections import Counter

import test_api_v1 as V

from lutin import api_v1
from lutin.api_v1 import openapi


def setUpModule():
    V.setUpModule()


class Described(unittest.TestCase):
    def setUp(self):
        self.document = json.loads(json.dumps(openapi.document()))
        self.operations = {
            (method.upper(), path): operation
            for path, methods in self.document["paths"].items()
            for method, operation in methods.items()
        }

    def test_every_route_of_the_table_and_nothing_else_with_its_right(self):
        described = {key: operation["x-lutin-right"] for key, operation in self.operations.items()}
        self.assertEqual(described, {(e["method"], e["path"]): e["right"] for e in api_v1.table()})

    def test_a_public_route_is_the_only_one_that_asks_nothing(self):
        for key, operation in self.operations.items():
            self.assertEqual(operation["security"] == [], operation["x-lutin-right"] == api_v1.PUBLIC, key)
            asks_token = any("page_token" in way for way in operation["security"])
            self.assertEqual(asks_token, operation["x-lutin-right"] not in (api_v1.PUBLIC, api_v1.READ), key)

    def test_each_route_has_its_own_name_its_words_and_its_parameters(self):
        names = Counter(operation["operationId"] for operation in self.operations.values())
        self.assertEqual([name for name, count in names.items() if count > 1], [])
        for (method, path), operation in self.operations.items():
            self.assertTrue(operation["summary"], (method, path))
            named = [p["name"] for p in operation.get("parameters", [])]
            self.assertEqual(named, re.findall(r"\{(\w+)\}", path), (method, path))
            self.assertEqual("requestBody" in operation, method in api_v1.WITH_BODY, (method, path))

    def test_every_reference_leads_somewhere(self):
        for reference in set(re.findall(r'"\$ref": "#/([^"]+)"', json.dumps(self.document))):
            found = self.document
            for step in reference.split("/"):
                found = found[step]

    def test_it_is_served_to_a_session_only(self):
        self.assertEqual(V.call("GET", "/api/v1/openapi", V.ELSEWHERE)[0], 401)
        status, answer = V.call("GET", "/api/v1/openapi", V.DEVICE)
        self.assertEqual((status, answer["openapi"], len(answer["paths"])), (200, "3.1.0", len(self.document["paths"])))


if __name__ == "__main__":
    unittest.main()
