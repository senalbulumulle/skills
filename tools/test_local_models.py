import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "mcp/local-ai/ollama-local"))
import local_models


class LocalModels(unittest.TestCase):
    @patch.object(local_models, "request")
    def test_inventory(self, request):
        request.return_value = {"models": [{"name": local_models.MODELS["text"].lower()}]}
        rows = local_models.list_models()["models"]
        self.assertEqual([m["task"] for m in rows if m["installed"]], ["text"])
        self.assertEqual({m["task"] for m in rows}, set(local_models.MODELS))
        request.assert_called_once_with("/api/tags")

    @patch.object(local_models, "request")
    def test_code_budget_and_truncation(self, request):
        model = local_models.MODELS["code"]
        request.return_value = {"done": True, "done_reason": "length", "model": model,
                                "message": {"content": "x"}, "eval_count": 1}
        result = local_models.delegate("example", "code", 1)
        path, body = request.call_args.args
        self.assertEqual((path, body["model"], body["options"]["num_predict"]), ("/api/chat", model, 1))
        self.assertFalse(body["stream"])
        self.assertEqual((result["done_reason"], result["output_tokens"]), ("length", 1))

    @patch.object(local_models, "request")
    def test_refactor_route_isolated_from_code_questions(self, request):
        prompt = "Flatten the nesting in this function."
        request.return_value = {"done": True, "model": local_models.CODE_MODEL,
                                "message": {"content": "draft"}, "done_reason": "length"}
        result = local_models.delegate(prompt, "refactor", 256)
        path, body = request.call_args.args
        self.assertEqual((path, body["model"]), ("/api/chat", local_models.MODELS["code"]))
        self.assertEqual(body["options"]["num_predict"], 256)
        self.assertEqual([m["role"] for m in body["messages"]], ["system", "user", "assistant", "user"])
        self.assertIn(prompt, body["messages"][-1]["content"])
        self.assertEqual(result["done_reason"], "length")
        local_models.delegate(prompt, "code")
        self.assertEqual(request.call_args.args[1]["messages"], [{"role": "user", "content": prompt}])

    def test_design_reference(self):
        select = local_models.design_reference.select
        self.assertIn("dots", select("critique", "Status is shown with red and green dots.")["brief"])
        self.assertIsNone(select("critique", "xyzzy"))

    @patch.object(local_models, "request")
    def test_design_task_matches_training_prompt(self, request):
        request.return_value = {"done": True, "message": {"content": "One idea."},
                                "model": local_models.DESIGN_MODEL}
        for task in local_models.DESIGN_TASKS:
            with self.subTest(task=task):
                local_models.delegate("Pocket radio catalog", task)
                body = request.call_args.args[1]
                self.assertEqual(body["model"], local_models.DESIGN_MODEL)
                self.assertEqual(body["messages"][-1], {"role": "user", "content": f"Interface {task}\nPocket radio catalog"})

    @patch.object(local_models, "request")
    def test_invalid_input_skips_inference(self, request):
        for args in [(" ",), ("é" * 1501,), ("x", "other"), ("x", "text", 0), ("x", "code", 513)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                local_models.delegate(*args)
        request.assert_not_called()
