"""Isolated unit tests for gravity_shared.token_efficiency (100% stdlib, 0 I/O)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
SHARED_ROOT = REPO_ROOT / "shared"
if str(SHARED_ROOT) not in sys.path:
    sys.path.insert(0, str(SHARED_ROOT))

from gravity_shared.token_efficiency import (  # noqa: E402
    MAX_CONTEXT_SERIES_POINTS,
    finalize_efficiency,
    new_efficiency_acc,
    update_efficiency_acc,
)


def _run_steps(steps: list[dict[str, object]], **finalize_kwargs: object) -> dict[str, object]:
    acc = new_efficiency_acc()
    for step in steps:
        update_efficiency_acc(acc, step)  # type: ignore[arg-type]
    return finalize_efficiency(acc, **finalize_kwargs)  # type: ignore[arg-type]


class TestTokenEfficiencyEmptyAndParity(unittest.TestCase):
    def test_empty_accumulator_defaults(self) -> None:
        res = _run_steps([])
        self.assertEqual(res["auto_compact_count"], 0)
        self.assertEqual(res["manual_compact_count"], 0)
        self.assertEqual(res["compaction_count"], 0)
        self.assertEqual(res["total_new_tokens"], 0)
        self.assertEqual(res["efficiency_pct"], 0.0)
        self.assertEqual(res["mutation_count"], 0)
        self.assertIsNone(res["new_tokens_per_mutation"])
        self.assertEqual(res["image_reads_root_count"], 0)
        self.assertEqual(res["turns_over_250k_count"], 0)
        self.assertEqual(res["turns_over_250k_pct"], 0.0)
        self.assertEqual(res["avg_context_tokens"], 0)
        self.assertEqual(res["max_context_tokens"], 0)
        self.assertEqual(res["last_context_tokens"], 0)
        self.assertEqual(res["context_series"], [])
        self.assertEqual(res["error_breakdown"], {"api_503": 0, "hook_denial": 0, "tool_error": 0})
        self.assertIsNone(res["root_token_share_pct"])

    def test_ssot_and_projected_copy_sha256_match(self) -> None:
        ssot = (REPO_ROOT / "shared" / "gravity_shared" / "token_efficiency.py").read_bytes()
        proj = (REPO_ROOT / "plugin" / "_shared" / "token_efficiency.py").read_bytes()
        self.assertEqual(hashlib.sha256(ssot).hexdigest(), hashlib.sha256(proj).hexdigest())
        self.assertLess(len(ssot.decode("utf-8").splitlines()), 300)


class TestCompactionClassification(unittest.TestCase):
    def test_manual_vs_auto_compact_rules(self) -> None:
        steps = [
            # 1. Direct USER_INPUT /compact -> CHECKPOINT => manual
            {"type": "USER_INPUT", "content": "<USER_REQUEST>/compact</USER_REQUEST>"},
            {"type": "CHECKPOINT"},
            # 2. USER_INPUT /COMPACT focus + 1 SYSTEM_MESSAGE -> CHECKPOINT => manual
            {"type": "USER_INPUT", "content": "/COMPACT focus on tests"},
            {"type": "SYSTEM_MESSAGE", "content": "Compacting context..."},
            {"type": "CHECKPOINT"},
            # 3. /compact inside <SYSTEM_MESSAGE> must be ignored => auto
            {
                "type": "USER_INPUT",
                "content": "<SYSTEM_MESSAGE>Hint: use /compact</SYSTEM_MESSAGE>\n<USER_REQUEST>continue</USER_REQUEST>",
            },
            {"type": "CHECKPOINT"},
            # 4. Path containing /compact must be ignored => auto
            {"type": "USER_INPUT", "content": "Read /home/user/compact"},
            {"type": "CHECKPOINT"},
            # 5. PLANNER_RESPONSE between /compact and CHECKPOINT => auto
            {"type": "USER_INPUT", "content": "/compact"},
            {"type": "PLANNER_RESPONSE", "input_tokens": 100, "output_tokens": 20},
            {"type": "CHECKPOINT"},
            # 6. Plain CHECKPOINT with no preceding /compact => auto
            {"type": "CHECKPOINT"},
        ]
        res = _run_steps(steps)
        self.assertEqual(res["manual_compact_count"], 2)
        self.assertEqual(res["auto_compact_count"], 4)
        self.assertEqual(res["compaction_count"], 6)


class TestTokenClassificationMutationsAndImages(unittest.TestCase):
    def test_productive_meta_text_only_mutations_and_image_reads(self) -> None:
        steps = [
            # text-only: 1000 + 200 = 1200
            {"type": "PLANNER_RESPONSE", "input_tokens": 1000, "output_tokens": 200, "tool_calls": []},
            # meta-only (all in META_TOOLS): 2000 + 300 = 2300
            {
                "type": "PLANNER_RESPONSE",
                "input_tokens": 2000,
                "output_tokens": 300,
                "tool_calls": [{"name": "enter_plan_mode"}, {"name": "update_steps"}],
            },
            # mixed meta + productive -> productive: 3000 + 500 = 3500; 2 mutations + 2 image reads
            {
                "type": "PLANNER_RESPONSE",
                "input_tokens": 3000,
                "output_tokens": 500,
                "tool_calls": [
                    {"name": "manage_task"},
                    {"name": "edit_file", "args": {"Path": "src/a.py"}},
                    {"name": "write_file", "args": {"path": "src/b.py"}},
                    {"name": "read_file", "args": {"Path": "file:///tmp/screen.PNG"}},
                    {"name": "view_file", "args": {"AbsolutePath": "/tmp/diagram.webp"}},
                    {"name": "read_file", "args": {"Path": "src/c.py"}},
                ],
            },
            # additional mutation tools + jpg/jpeg
            {
                "type": "PLANNER_RESPONSE",
                "input_tokens": 900,
                "output_tokens": 100,
                "tool_calls": [
                    {"name": "replace_file_content"},
                    {"name": "multi_replace_file_content"},
                    {"name": "write_to_file"},
                    {"name": "view_file", "args": {"file_path": "a.jpg"}},
                    {"name": "read_file", "args": {"target_file": "b.JPEG"}},
                ],
            },
        ]
        res = _run_steps(steps, root_useful_tokens=750, total_useful_tokens=1000)
        self.assertEqual(res["text_only_new_tokens"], 1200)
        self.assertEqual(res["meta_new_tokens"], 2300)
        self.assertEqual(res["productive_new_tokens"], 4500)
        self.assertEqual(res["total_new_tokens"], 8000)
        self.assertEqual(res["efficiency_pct"], 56.2)
        self.assertEqual(res["mutation_count"], 5)
        self.assertEqual(res["new_tokens_per_mutation"], 1600)
        self.assertEqual(res["image_reads_root_count"], 4)
        self.assertEqual(res["root_token_share_pct"], 75.0)

    def test_root_share_none_when_missing_or_zero_total(self) -> None:
        self.assertIsNone(_run_steps([], root_useful_tokens=10, total_useful_tokens=0)["root_token_share_pct"])
        self.assertIsNone(_run_steps([], root_useful_tokens=None, total_useful_tokens=100)["root_token_share_pct"])
        self.assertEqual(_run_steps([], root_useful_tokens=0, total_useful_tokens=100)["root_token_share_pct"], 0.0)


class TestCacheSpikesModelSwitchAndContextSeries(unittest.TestCase):
    def test_model_switch_and_spike_suppression_after_checkpoint(self) -> None:
        steps = [
            # Turn 1: initial model, exactly 30_000 -> NOT a spike
            {"type": "PLANNER_RESPONSE", "model": "neon", "input_tokens": 30_000, "cache_read_tokens": 10_000, "output_tokens": 100},
            # Turn 2: same model, 35_000 -> cache spike
            {"type": "PLANNER_RESPONSE", "model": "neon", "input_tokens": 35_000, "cache_read_tokens": 100_000, "output_tokens": 100},
            # Turn 3: model switch neon -> hydrogen (40_000) -> model_switch, NOT cache_spike
            {"type": "PLANNER_RESPONSE", "model": "hydrogen", "input_tokens": 40_000, "cache_read_tokens": 220_000, "output_tokens": 100},
            # Compaction checkpoint
            {"type": "CHECKPOINT"},
            # Turn 4: immediately after CHECKPOINT, 45_000 -> excluded from cache_spike_count
            {"type": "PLANNER_RESPONSE", "model": "hydrogen", "input_tokens": 45_000, "cache_read_tokens": 5_000, "output_tokens": 100},
            # Turn 5: second turn after CHECKPOINT, 31_000 -> counted as cache_spike
            {"type": "PLANNER_RESPONSE", "model": "hydrogen", "input_tokens": 31_000, "cache_read_tokens": 219_000, "output_tokens": 100},
        ]
        res = _run_steps(steps)
        self.assertEqual(res["model_switch_count"], 1)
        self.assertEqual(res["model_switch_uncached_tokens"], 40_000)
        self.assertEqual(res["cache_spike_count"], 2)
        self.assertEqual(res["cache_spike_uncached_tokens"], 66_000)
        # Contexts: 40k, 135k, 260k (>=250k), 50k, 250k (>=250k)
        self.assertEqual(res["turns_over_250k_count"], 2)
        self.assertEqual(res["turns_over_250k_pct"], 40.0)
        self.assertEqual(res["max_context_tokens"], 260_000)
        self.assertEqual(res["last_context_tokens"], 250_000)
        self.assertEqual(res["avg_context_tokens"], 147_000)
        self.assertEqual(res["context_series"], [40_000, 135_000, 260_000, 50_000, 250_000])

    def test_context_series_downsampled_to_at_most_24_points(self) -> None:
        steps = [
            {"type": "PLANNER_RESPONSE", "input_tokens": (i + 1) * 1000, "cache_read_tokens": 0, "output_tokens": 10}
            for i in range(60)
        ]
        res1 = _run_steps(steps)
        res2 = _run_steps(steps)
        series = res1["context_series"]
        self.assertEqual(series, res2["context_series"])
        self.assertEqual(len(series), MAX_CONTEXT_SERIES_POINTS)
        self.assertEqual(series[0], 1000)
        self.assertEqual(series[-1], 60_000)
        self.assertTrue(all(isinstance(v, int) for v in series))


class TestErrorsAndNestedAntigravitySchema(unittest.TestCase):
    def test_error_breakdown_buckets(self) -> None:
        steps = [
            {"type": "ERROR_MESSAGE", "status": "ERROR", "content": "HTTP 503 Service UNAVAILABLE"},
            {"type": "ERROR_MESSAGE", "content": "429 Too Many Requests"},
            {"type": "GENERIC", "status": "ERROR", "content": "Blocked by pre-tool hook safety policy"},
            {"type": "ERROR_MESSAGE", "status": "ERROR", "content": "Action denied by user rule"},
            {"type": "GENERIC", "status": "ERROR", "content": "Unexpected failure"},
            {"type": "GENERIC", "status": "DONE", "content": "Command exited with code 2\nCommand output:\nfail"},
            # Preview body containing "Command exited with code 1" must NOT count as shell error
            {"type": "GENERIC", "status": "DONE", "content": "Showing lines 1-5\nCommand exited with code 1"},
        ]
        res = _run_steps(steps)
        self.assertEqual(res["error_breakdown"], {"api_503": 2, "hook_denial": 2, "tool_error": 2})

    def test_nested_antigravity_jsonl_shapes(self) -> None:
        steps = [
            {"type": "USER_INPUT", "userInput": {"items": [{"text": "/compact"}]}},
            {"type": "CHECKPOINT"},
            {
                "type": "PLANNER_RESPONSE",
                "plannerResponse": {
                    "metadata": {
                        "model": "claude-sonnet",
                        "usage": {
                            "inputTokens": "50000",
                            "outputTokens": "1200",
                            "cacheReadTokens": "210000",
                        },
                    },
                    "toolCalls": [
                        {"name": "edit_file", "arguments": json.dumps({"TargetFile": "foo.py"})},
                        {"toolName": "read_file", "argumentsJson": json.dumps({"file": "shot.jpeg"})},
                    ],
                },
            },
            {
                "type": "ERROR_MESSAGE",
                "errorMessage": {"error": {"userErrorMessage": "Upstream 503 UNAVAILABLE"}},
            },
        ]
        res = _run_steps(steps)
        self.assertEqual(res["manual_compact_count"], 1)
        self.assertEqual(res["productive_new_tokens"], 51_200)
        self.assertEqual(res["mutation_count"], 1)
        self.assertEqual(res["image_reads_root_count"], 1)
        self.assertEqual(res["cache_spike_count"], 0)  # suppressed right after CHECKPOINT
        self.assertEqual(res["turns_over_250k_count"], 1)
        self.assertEqual(res["max_context_tokens"], 260_000)
        self.assertEqual(res["error_breakdown"]["api_503"], 1)


if __name__ == "__main__":
    unittest.main()
