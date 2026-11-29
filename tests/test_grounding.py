import unittest

from ontorbit.contracts.model import ModelDefinition, STARTER
from ontorbit.errors import DomainError
from ontorbit.facts import explicit_candidates, grounded


class GroundingTests(unittest.TestCase):
    def setUp(self):
        self.row = {"id": "r-2", "body": "项目：星桥；交付日期：2026年6月30日。"}

    def test_typed_value_and_quote(self):
        (raw,) = explicit_candidates(STARTER, self.row)
        fact = grounded(STARTER, self.row, raw)
        self.assertEqual(fact.value, "2026-06-30")
        self.assertIn(fact.quote, self.row["body"])

    def test_rejects_wrong_date_source_and_subject(self):
        (raw,) = explicit_candidates(STARTER, self.row)
        for change in (
            {"value": "2026-07-15"},
            {"quote": "另一段原文"},
            {"subject": "另一个项目"},
            {"unit_id": "other"},
        ):
            with self.subTest(change=change), self.assertRaises(DomainError):
                grounded(STARTER, self.row, raw | change)

    def test_relation_direction_must_match_the_ontology(self):
        row = {"id": "r-3", "body": "云桥研究所负责星桥项目。"}
        raw = dict(
            unit_id=row["id"],
            kind="relation",
            object_type="Organization",
            subject="云桥研究所",
            field="leads",
            value="星桥项目",
            quote=row["body"],
        )
        self.assertEqual(grounded(STARTER, row, raw).value, "星桥项目")
        with self.assertRaises(DomainError):
            grounded(STARTER, row, raw | {"object_type": "Project"})

    def test_dangling_endpoints(self):
        data = STARTER.model_dump()
        data["relations"][0]["target"] = "Unknown"
        with self.assertRaises(ValueError):
            ModelDefinition.model_validate(data)

    def test_type_label_cannot_replace_an_explicit_entity_name(self):
        (raw,) = explicit_candidates(STARTER, self.row)
        with self.assertRaises(DomainError):
            grounded(STARTER, self.row, raw | {"subject": "项目"})

    def test_another_date_in_the_same_passage_cannot_ground_this_field(self):
        row = {"id": "r-4", "body": "项目：星桥；交付日期：2026-06-30；复核日期：2026-07-15。"}
        (raw,) = explicit_candidates(STARTER, row)
        self.assertEqual(grounded(STARTER, row, raw).value, "2026-06-30")
        with self.assertRaises(DomainError):
            grounded(STARTER, row, raw | {"value": "2026-07-15"})
