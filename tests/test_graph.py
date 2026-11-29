import unittest
from socket import gaierror
from unittest.mock import patch

from ontorbit import graph
from ontorbit.errors import DomainError


class GraphStorageTests(unittest.TestCase):
    def test_disconnected_compose_hostname_is_reported_as_unavailable(self):
        failure = ValueError("Cannot resolve address")
        failure.__cause__ = gaierror("service not found")
        with patch("ontorbit.graph.driver", side_effect=failure), self.assertRaises(DomainError) as error:
            with graph.session():
                pass
        self.assertEqual((error.exception.code, error.exception.status), ("graph_unavailable", 503))

    def test_entity_types_and_large_integer_values_survive_projection(self):
        types = {
            "Asset": {"name": "资产", "properties": [{"id": "serial", "name": "序列号"}]},
            "Team": {"name": "团队"},
        }
        fact = {
            "id": "fact-1",
            "version": 1,
            "kind": "property",
            "object_type": "Asset",
            "subject": "同名",
            "field": "serial",
            "value": 2**72,
            "unit_id": "u",
            "quote": "原文",
            "revision_id": "r",
            "filename": "资料",
            "number": 1,
            "label": "第 1 行",
        }
        record = graph.fact_record(fact, types, {})
        self.assertEqual(record["value"], str(2**72))
        edge = graph.fact_record(
            {**fact, "kind": "relation", "field": "leads", "object_type": "Team", "value": "同名"},
            types,
            {"leads": {"target": "Asset", "name": "负责"}},
        )
        self.assertEqual(edge["target_id"], record["source_id"])
        self.assertNotEqual(edge["source_id"], edge["target_id"])
