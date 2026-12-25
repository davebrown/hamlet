import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from hamlet import prompt_compare, prompt_v2, prompts, providers
from hamlet.acceptance import digest, freeze_bytes, freeze_json
from hamlet.hosted import _safe_result


def openai_payload(text):
    return {"model": "gpt-6.1-terra", "status": "completed",
            "output": [{"type": "message", "role": "assistant", "status": "completed",
                        "content": [{"type": "output_text", "text": text}]}],
            "usage": {"input_tokens": 100, "output_tokens": 9,
                      "input_tokens_details": {"cached_tokens": 0},
                      "output_tokens_details": {"reasoning_tokens": 0}}}


class ScoreParsingTests(unittest.TestCase):
    def test_label_score_is_strict(self):
        self.assertEqual(providers._label_score('{"label":"spam","score":50}'), ("spam", 50))
        self.assertEqual(providers._label_score('{"label":"ham","score":0}'), ("ham", 0))
        for text in ('{"label":"ham","score":50}', '{"label":"spam","score":49}',
                     '{"label":"ham","score":12.0}', '{"label":"ham","score":true}',
                     '{"label":"ham","score":101}', '{"label":"ham"}',
                     '{"label":"ham","score":1,"why":"x"}', 'ham'):
            self.assertEqual(providers._label_score(text), ("invalid", None), text)

    def test_result_and_safe_result_keep_only_valid_scores(self):
        good = providers._result("gpt-6.1-terra", openai_payload('{"label":"spam","score":91}'),
                                 "label_score")
        self.assertEqual((good["predicted"], good["score"]), ("spam", 91))
        self.assertEqual(_safe_result(good)["score"], 91)
        bad = providers._result("gpt-6.1-terra", openai_payload('{"label":"spam","score":9}'),
                                "label_score")
        self.assertEqual(bad["predicted"], "invalid")
        self.assertNotIn("score", _safe_result(bad))
        v1 = providers._result("gpt-6.1-terra", openai_payload('{"label":"ham"}'))
        self.assertEqual(v1["predicted"], "ham")
        self.assertNotIn("score", v1)

    def test_unknown_output_is_rejected_before_any_request(self):
        with self.assertRaises(providers.ProviderError):
            providers.classify("gpt-6.1-terra", "s", "u", {"OPENAI_API_KEY": "k"}, output="x")


class PromptCompareTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.base = {
            "input_tokens": 100, "output_tokens": 9, "cached_input_tokens": 0,
            "reasoning_tokens": 0, "uncached_input_tokens": 100, "cache_write_input_tokens": 0,
            "cache_write_short_tokens": 0, "cache_write_long_tokens": 0,
            "estimated_cost_usd": .0002, "usage_complete": True,
            "returned_model": "gpt-6.2-sol", "stop_reason": "completed"}

    def plan_dir(self, variant="spam-v2.1", v2_system=None):
        items = [{"index": i, "sha256": f"{i:064x}", "effective_sha256": f"{i:064x}",
                  "cohort": "random:x", "expected": label, "user": "{}",
                  "input_sha256": hashlib.sha256(b"{}").hexdigest()}
                 for i, label in enumerate(("ham", "spam", "spam"))]
        data = "".join(json.dumps(i, sort_keys=True) + "\n" for i in items).encode()
        plan = {"kind": prompt_compare.VERSION, "arm_order": ["spam-v1", variant],
                "arms": {"spam-v1": {"system": prompts.SPAM_SYSTEM_PROMPT},
                         variant: {"system": v2_system or prompt_v2.PROMPTS[variant]}},
                "inputs_sha256": hashlib.sha256(data).hexdigest(), "messages": len(items)}
        directory = self.root / "runs" / f"prompt-compare-{digest(plan)}"
        freeze_bytes(directory / "inputs.jsonl", data)
        freeze_json(directory / "plan.json", plan)
        return directory

    def fake(self, model, system, user, environment, *, output="label"):
        if output == "label":
            return {**self.base, "predicted": "spam"}
        return {**self.base, "predicted": "ham", "score": 30}

    def test_runs_both_prompts_with_their_outputs_and_reports_thresholds(self):
        directory = self.plan_dir()
        plan, items = prompt_compare.load(directory)
        self.assertEqual([r["arm"] for r in prompt_compare.schedule(plan, items)][:4],
                         ["spam-v1", "spam-v2.1", "spam-v2.1", "spam-v1"])
        with patch.object(prompt_compare.providers, "classify", side_effect=self.fake) as call:
            report = prompt_compare.evaluate(directory, self.root, "gpt-6.2-sol",
                                             environment={}, max_cost_usd=1)
        self.assertTrue(report["complete"])
        with patch.object(prompt_compare.providers, "classify") as again:
            resumed = prompt_compare.evaluate(directory, self.root, "gpt-6.2-sol",
                                              environment={}, max_cost_usd=1)
        again.assert_not_called()
        self.assertTrue(resumed["complete"])
        self.assertEqual({c.args[1]: c.kwargs["output"] for c in call.call_args_list},
                         {prompts.SPAM_SYSTEM_PROMPT: "label",
                          prompt_v2.SPAM_V2_1_SYSTEM_PROMPT: "label_score"})
        self.assertEqual(report["arms"]["spam-v1"]["confusion"],
                         {"ham_as_spam": 1, "spam_as_spam": 2})
        self.assertEqual(report["changes_vs_base"],
                         {"paired": 3, "changed": 3, "fixed": 1, "broken": 2,
                          "ham_fixed": 1, "ham_broken": 0, "spam_fixed": 0, "spam_broken": 2})
        points = {p["threshold"]: p for p in report["operating_points"]}
        self.assertEqual((points[30]["ham_fp"], points[30]["spam_caught"]), (1, 2))
        self.assertEqual((points[40]["ham_fp"], points[40]["spam_caught"]), (0, 0))

    def test_refuses_when_prompt_changed_after_preparation(self):
        directory = self.plan_dir(v2_system="an older wording")
        with patch.object(prompt_compare.providers, "classify") as call:
            with self.assertRaisesRegex(ValueError, "changed"):
                prompt_compare.evaluate(directory, self.root, "gpt-6.2-sol",
                                        environment={}, max_cost_usd=1)
        call.assert_not_called()

    def test_history_arm_prefixes_the_frozen_line_and_base_can_be_scored(self):
        items = [{"index": i, "sha256": f"{i:064x}", "effective_sha256": f"{i:064x}",
                  "cohort": "random:x", "expected": label, "user": "{}",
                  "input_sha256": hashlib.sha256(b"{}").hexdigest(),
                  "history_line": f"Sender history: none for s{i}.example."}
                 for i, label in enumerate(("ham", "spam"))]
        data = "".join(json.dumps(i, sort_keys=True) + "\n" for i in items).encode()
        plan = {"kind": prompt_compare.VERSION, "arm_order": ["spam-v2.1", "spam-v2.2"],
                "arms": {arm: prompt_compare.arm_config(arm) for arm in ("spam-v2.1", "spam-v2.2")},
                "inputs_sha256": hashlib.sha256(data).hexdigest(), "messages": len(items)}
        self.assertNotIn("history", plan["arms"]["spam-v2.1"])
        directory = self.root / "runs" / f"prompt-compare-{digest(plan)}"
        freeze_bytes(directory / "inputs.jsonl", data)
        freeze_json(directory / "plan.json", plan)
        sent = []

        def fake(model, system, user, environment, *, output="label"):
            sent.append((system, user, output))
            spam = user.endswith("{}") and "s1." in user if "history" in user else False
            return {**self.base, "predicted": "ham", "score": 10 + spam}

        with patch.object(prompt_compare.providers, "classify", side_effect=fake):
            report = prompt_compare.evaluate(directory, self.root, "gpt-6.2-sol",
                                             environment={}, max_cost_usd=1)
        self.assertTrue(report["complete"])
        by_system = {}
        for system, user, out in sent:
            by_system.setdefault(system, set()).add((user, out))
        self.assertEqual(by_system[prompt_v2.SPAM_V2_1_SYSTEM_PROMPT], {("{}", "label_score")})
        self.assertEqual(by_system[prompt_v2.SPAM_V2_2_SYSTEM_PROMPT],
                         {("Sender history: none for s0.example.\n\n{}", "label_score"),
                          ("Sender history: none for s1.example.\n\n{}", "label_score")})
        self.assertEqual(report["base"], "spam-v2.1")
        self.assertIn("base_operating_points", report)


if __name__ == "__main__":
    unittest.main()
