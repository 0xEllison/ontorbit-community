import unittest
from unittest.mock import patch

from ontorbit.contracts.model import STARTER
from ontorbit.errors import DomainError
from ontorbit.facts import verify_candidates
from ontorbit.model_service import complete


class ModelResultTests(unittest.TestCase):
    def test_collection_reply_does_not_bypass_evidence_validation(self):
        raw = '[{"unit_id":"missing","kind":"property","object_type":"Project","value":"2026-07-15"}]'
        with patch("ontorbit.model_service.chat", return_value=raw):
            result = complete({}, "", {}, collection="facts")
        candidates, omitted = verify_candidates(STARTER, {}, result["facts"])
        self.assertEqual((candidates, omitted), ([], 1))

    def test_answer_requires_an_object_and_malformed_json_remains_an_error(self):
        for raw in ("[]", "unstructured prose"):
            with (
                self.subTest(raw=raw),
                patch("ontorbit.model_service.chat", return_value=raw),
                self.assertRaises(DomainError),
            ):
                complete({}, "", {})
