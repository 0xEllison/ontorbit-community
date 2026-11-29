import unittest
from unittest.mock import patch

from ontorbit.answers import compose
from ontorbit.errors import DomainError


class AnswerEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.settings = {"model": "local"}
        self.items = [
            {
                "key": "F1",
                "kind": "fact",
                "subject": "星桥",
                "field_name": "交付日期",
                "record": "星桥 · 交付日期 = 2026-07-15",
                "filename": "补充协议",
                "label": "第 2 段",
                "quote": "交付日期为2026年7月15日。",
            },
            {
                "key": "S1",
                "kind": "source",
                "filename": "计划",
                "label": "第 1 页",
                "quote": "交付日期为2026年6月30日。",
            },
        ]

    def test_explicit_current_field_uses_the_adopted_ledger(self):
        with patch("ontorbit.answers.complete", side_effect=AssertionError("unnecessary model call")):
            answer = compose(self.settings, "星桥当前的交付日期是什么？", [], self.items)
        self.assertEqual(answer["mode"], "ledger")
        self.assertEqual(answer["citations"], self.items[:1])

    def test_model_reference_numbers_map_to_immutable_sources(self):
        with patch(
            "ontorbit.answers.complete",
            return_value={"answer": "六月和七月的约定不同 [2]。", "citations": [2]},
        ):
            answer = compose(self.settings, "星桥当前的交付日期和原来相比有什么变化？", [], self.items)
        self.assertEqual(answer["mode"], "model")
        self.assertIn("[S1]", answer["text"])
        self.assertEqual(answer["citations"], self.items[1:])

    def test_unknown_or_unlisted_model_citations_are_refused(self):
        for result in (
            {"answer": "a", "citations": [7]},
            {"answer": "a [2]", "citations": [1]},
            {"answer": "a", "citations": []},
        ):
            with (
                self.subTest(result=result),
                patch("ontorbit.answers.complete", return_value=result),
                self.assertRaises(DomainError),
            ):
                compose(self.settings, "资料写了什么？", [], self.items)
