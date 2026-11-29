import unittest
from types import SimpleNamespace
from unittest.mock import patch

from ontorbit import facts, maintenance, model_service
from ontorbit.facts import event_quote
from ontorbit.knowledge import ocr, vectors
from ontorbit.knowledge.sampling import evidence_window, modelling_sources


class ComponentContractTests(unittest.TestCase):
    def test_document_sampling_includes_an_explicit_record_near_the_end_of_a_long_page(self):
        record = "标准条目：备份介质；保存期限：三年；位置：档案室。"
        long_page = {"id": "late", "body": "该项是否需要进一步讨论？\n" * 80 + record}
        rows = [{"id": str(i), "body": "尚待讨论。"} for i in range(20)] + [long_page]
        self.assertIn(long_page, modelling_sources(rows, rows[:3]))
        _, text = evidence_window(long_page["body"], 90)
        self.assertIn(record, text)
        self.assertIn(text, long_page["body"])

    def test_literal_overlap_cannot_override_a_failed_semantic_check(self):
        text = "用术语表规范标题。"
        c = facts.Candidate(
            unit_id="one",
            object_type="Glossary",
            kind="property",
            subject="术语表",
            field="title",
            value="规范标题",
            quote=text,
        )
        model = SimpleNamespace(
            objects=[
                SimpleNamespace(
                    id="Glossary", name="术语表", properties=[SimpleNamespace(id="title", name="标题")]
                )
            ]
        )
        with patch("ontorbit.facts.complete", return_value={"supported": []}) as check:
            self.assertEqual(facts.entailed({}, model, {"one": {"body": text}}, [c]), [])
        self.assertEqual(check.call_args.args[2][0]["quote"], text)

    def test_models_never_inherit_a_secret_from_another_host(self):
        settings = {
            "base_url": "https://chat.example/v1",
            "secret": "encrypted",
            "model": "chat",
            "services": {"embedding": {"base_url": "https://vectors.example/v1", "model": "embed"}},
        }
        self.assertEqual(model_service.route(settings, "embedding")["secret"], "")
        self.assertEqual(model_service.route(settings, "answer")["secret"], "encrypted")
        self.assertFalse(model_service.route(settings, "rerank")["model"])

    def test_event_citation_requires_one_explicit_key_in_the_same_source_sentence(self):
        obj = SimpleNamespace(
            event_spec=SimpleNamespace(event_key_field="key"),
            properties=[SimpleNamespace(id="key", name="事件编号")],
        )
        clause = "主体标识为设备甲"
        sentence = "事件编号 EV-42，" + clause
        self.assertEqual(event_quote(obj, "EV-42", clause, sentence + "。"), sentence)
        for text in (
            "事件编号 EV-420，" + clause,
            "事件编号 EV-42。" + clause,
            sentence + "，事件编号 EV-43",
            sentence + "。" + sentence,
        ):
            self.assertEqual(event_quote(obj, "EV-42", clause, text), clause)

    def test_mineru_pages_preserve_physical_numbers_and_ignore_footer(self):
        result = ocr.tianshu_pages(
            {
                "json_content": [
                    {"page_idx": 1, "type": "text", "text": "第2页文字"},
                    {"page_idx": 0, "type": "page_footer", "text": "1"},
                ]
            },
            2,
        )
        self.assertEqual(result, ["", "第2页文字"])
        with self.assertRaises(ValueError):
            ocr.tianshu_pages({"json_content": [{"page_idx": 2, "text": "wrong page"}]}, 2)

    def test_vector_windows_refer_to_exact_original_offsets(self):
        body = "前段内容" * 680 + "晚段证据"
        parts = list(
            vectors.chunks(
                "原件.pdf", [{"id": "rev-2", "sha256": "hash", "section": "附录", "body": body}]
            )
        )
        self.assertGreater(len(parts), 1)
        self.assertIn("晚段证据", parts[-1]["input"])
        for p in parts:
            self.assertEqual(p["input"].split("\n", 1)[1], body[p["start"] : p["end"]])
        self.assertLess(parts[1]["start"], parts[0]["end"])

    def test_rule_inspection_preserves_missing_and_manual_outcomes(self):
        fields = {"amount": {"type": "decimal"}}
        rule = {"conditions": [{"field_id": "amount", "operator": "gte", "value": "9.5"}]}
        self.assertEqual(maintenance.rule_outcome(rule, fields, {}), "unknown")
        self.assertEqual(maintenance.rule_outcome(rule, fields, {"amount": "10.0"}), "passed")
        self.assertEqual(maintenance.rule_outcome(rule, fields, {"amount": "2"}), "failed")
        self.assertEqual(
            maintenance.rule_outcome({**rule, "mode": "manual"}, fields, {}), "manual_review"
        )
