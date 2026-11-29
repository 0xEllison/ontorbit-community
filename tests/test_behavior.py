import copy
import unittest

from pydantic import ValidationError

from ontorbit.contracts.model import STARTER, ModelDefinition
from ontorbit.ontology import merge_suggestion


class BehaviorModelTests(unittest.TestCase):
    def setUp(self):
        self.draft = STARTER.model_dump(exclude_defaults=True)
        self.suggestion = {
            "objects": [
                {
                    "id": "Project",
                    "lifecycle": {
                        "states": ["active", "done"],
                        "state_names": {"active": "执行中", "done": "已交付"},
                        "initial_state": "active",
                        "transitions": [
                            {
                                "id": "finish",
                                "name": "完成交付",
                                "from_state": "active",
                                "to_state": "done",
                                "rule_ids": ["ready"],
                                "required_event_type_ids": ["Acceptance"],
                            }
                        ],
                    },
                },
                {
                    "id": "Acceptance",
                    "name": "项目验收",
                    "category": "event",
                    "properties": [
                        {"id": "key", "name": "验收号"},
                        {"id": "subject", "name": "项目"},
                        {"id": "time", "name": "验收时间", "type": "datetime"},
                    ],
                    "event_spec": {
                        "event_key_field": "key",
                        "subject_type_id": "Project",
                        "subject_key_field": "subject",
                        "occurred_at_field": "time",
                        "transition_id": "finish",
                    },
                },
            ],
            "rules": [
                {
                    "id": "ready",
                    "name": "已登记交付日",
                    "object_type_id": "Project",
                    "conditions": [{"field_id": "delivery_date", "operator": "exists"}],
                }
            ],
        }

    def test_assistant_merges_a_connected_model_and_respects_published_ids(self):
        model = merge_suggestion(self.draft, self.suggestion)
        saved = model.model_dump(exclude_defaults=True)
        self.assertEqual(model, ModelDefinition.model_validate(saved))
        self.assertEqual(merge_suggestion(copy.deepcopy(saved), self.suggestion), model)
        extra = {
            "objects": [
                {
                    "id": "Project",
                    "lifecycle": {
                        "states": ["paused"],
                        "state_names": {"paused": "暂停"},
                        "transitions": [
                            {"id": "pause", "name": "暂停", "from_state": "active", "to_state": "paused"}
                        ],
                    },
                }
            ]
        }
        extended = merge_suggestion(copy.deepcopy(saved), extra)
        self.assertEqual(extended.objects[0].lifecycle.initial_state, "active")
        self.assertEqual(len(extended.objects[0].lifecycle.transitions), 2)
        self.assertEqual(extended.objects[0].properties, STARTER.objects[0].properties)

    def test_grouped_event_suggestions_receive_the_same_validation(self):
        suggestion = copy.deepcopy(self.suggestion)
        suggestion["events"] = [suggestion["objects"].pop()]
        suggestion["lifecycles"] = {"Project": suggestion["objects"][0].pop("lifecycle")}
        model = merge_suggestion(self.draft, suggestion)
        self.assertEqual(model.objects[-1].event_spec.transition_id, "finish")
        suggestion["events"][0]["event_spec"]["subject_type_id"] = "missing"
        with self.assertRaises(ValidationError):
            merge_suggestion(STARTER.model_dump(exclude_defaults=True), suggestion)

    def test_inline_event_and_rule_bind_to_their_own_transition(self):
        obj = copy.deepcopy(self.suggestion["objects"][0])
        tr = obj["lifecycle"]["transitions"][0]
        del tr["required_event_type_ids"], tr["rule_ids"]
        tr.update(required_events=[{"id": "Acceptance", "name": "验收"}], rules=self.suggestion["rules"])
        model = merge_suggestion(self.draft, {"objects": [obj]})
        event, transition = model.objects[-1], model.objects[0].lifecycle.transitions[0]
        self.assertEqual(
            (transition.rule_ids, transition.required_event_type_ids), (["ready"], ["Acceptance"])
        )
        self.assertEqual(event.event_spec.subject_type_id, "Project")
        self.assertEqual(event.event_spec.transition_id, "finish")
        self.assertEqual([p.type for p in event.properties], ["text", "text", "datetime"])

    def test_identical_inline_and_standalone_declarations_share_one_event_and_rule(self):
        suggestion = copy.deepcopy(self.suggestion)
        tr = suggestion["objects"][0]["lifecycle"]["transitions"][0]
        declaration = suggestion["objects"][1]
        spec = declaration["event_spec"]
        flat = {
            "id": "acceptance_inline",
            "name": declaration["name"],
            "properties": declaration["properties"],
            **spec,
        }
        tr.update(required_events=[flat], rules=[dict(suggestion["rules"][0])])
        del (
            tr["required_event_type_ids"],
            tr["rule_ids"],
            suggestion["rules"][0]["object_type_id"],
            spec["transition_id"],
        )
        model = merge_suggestion(self.draft, suggestion)
        self.assertEqual([o.id for o in model.objects if o.category == "event"], ["Acceptance"])
        self.assertEqual(model.objects[-1].event_spec.transition_id, "finish")
        self.assertEqual(model.objects[0].lifecycle.transitions[0].required_event_type_ids, ["Acceptance"])
        self.assertEqual([r.object_type_id for r in model.rules], ["Project"])

    def test_dangling_event_rule_and_state_links_are_rejected(self):
        saved = merge_suggestion(self.draft, self.suggestion).model_dump(exclude_defaults=True)
        for name, mutate in (
            ("missing state", lambda life, event, rule: life.update(initial_state="absent")),
            ("missing rule", lambda life, event, rule: life["transitions"][0].update(rule_ids=["absent"])),
            (
                "cross-subject event",
                lambda life, event, rule: event["event_spec"].update(subject_type_id="Organization"),
            ),
            (
                "missing time field",
                lambda life, event, rule: event["event_spec"].update(occurred_at_field="key"),
            ),
            ("two placements", lambda life, event, rule: event["event_spec"].update(state_id="done")),
            ("no condition", lambda life, event, rule: rule.update(conditions=[])),
            ("invalid field", lambda life, event, rule: rule["conditions"][0].update(field_id="absent")),
        ):
            invalid = copy.deepcopy(saved)
            mutate(invalid["objects"][0]["lifecycle"], invalid["objects"][-1], invalid["rules"][0])
            with self.subTest(name=name), self.assertRaises(ValidationError):
                ModelDefinition.model_validate(invalid)
