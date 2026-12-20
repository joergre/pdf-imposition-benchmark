from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import sys

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))

import run_f4_vlm  # noqa: E402
import run_f5_agentic  # noqa: E402
from benchmark_common import (SEED, append_jsonl, box_iou, inclusion_recall,  # noqa: E402
                              load_resume_keys, normalized_box, percentile,
                              prediction_key, read_jsonl, stratified_subset, git_commit)
from run_f0_f1 import f0_boxes, fold_cut, infer_layout  # noqa: E402
from audit_cropbox_invariance import audit_page, select_audit_rows  # noqa: E402
from run_f4_vlm import (DEFAULT_MODELS, ModelRequest, extract_json_object,  # noqa: E402
                        parse_f4_response, resolve_provider)
from run_f5_agentic import AgentState, apply_agent_action  # noqa: E402
from evaluate_part2 import (exact_mcnemar, evaluate_rows, kendall_tau,  # noqa: E402
                            pareto_front, work_bootstrap)
from run_f2_f3_pod import CANDIDATES, normalize_prediction_document, pod_plan  # noqa: E402


def test_commit_hash_can_be_injected_on_exported_worker(monkeypatch):
    monkeypatch.setenv("BENCHMARK_COMMIT", "abc123")
    assert git_commit() == "abc123"


def test_f0_geometry_all_classes():
    assert f0_boxes("1->1") == [([0.0, 0.0, 1.0, 1.0], 0, 0)]
    assert f0_boxes("2->1")[0][0] == [0.0, 0.0, 0.5, 1.0]
    assert f0_boxes("2->1 (90°)")[0] == ([0.0, 0.0, 1.0, 0.5], 270, 90)
    assert len(f0_boxes("4->1")) == 4


def test_blank_slot_predictions_do_not_reuse_target_pages():
    from run_f0_f1 import make_predictions
    row = {"targets": [{"target_page": 21}]}
    pages = [p["target_page"] for p in make_predictions(row, f0_boxes("2->1"))]
    assert pages == [21, 22]


def test_box_metrics_and_validation():
    assert box_iou([0, 0, 1, 1], [0, 0, 1, 1]) == 1.0
    assert inclusion_recall([0, 0, 2, 1], [0, 0, 1, 1]) == 1.0
    assert normalized_box([-0.1, -0.1, 0.8, 0.5]) == [0.0, 0.0, 0.8, 0.5]
    with pytest.raises(ValueError):
        normalized_box([0.8, 0.2, 0.3, 0.5])


def test_fold_and_layout_are_deterministic_without_class_oracle():
    image = np.full((200, 300), 255, dtype=np.uint8)
    image[:, 148:153] = 0
    assert fold_cut(image, "vertical") == pytest.approx(0.5, abs=0.04)
    assert infer_layout(image)[0] in {"1->1", "2->1", "2->1 (90°)", "4->1"}


def test_resume_and_stratification(tmp_path):
    path = tmp_path / "predictions.jsonl"
    row = {"work_id": "w", "source_page": 1, "model": "m", "thinking": False,
           "prompt_sha256": "p", "predictions": []}
    append_jsonl(path, row)
    append_jsonl(path, row)
    assert len(read_jsonl(path)) == 1
    assert prediction_key(row) in load_resume_keys(path)
    rows = [{"work_id": c, "source_page": i} for c in "ab" for i in range(20)]
    sample = stratified_subset(rows, max_per_work=10, seed=SEED)
    assert len(sample) == 20
    assert stratified_subset(rows, 10, SEED) == sample


def test_response_parsing_and_deepinfra_resolution(monkeypatch):
    from run_f4_vlm import PROMPT
    assert "Class: 1->1" in PROMPT.format(class_name="1->1", target_pages=[1])
    parsed = parse_f4_response('noise ```json\n{"targets":[{"target_page":1,"box":[0,0,1,1],"rotation":0}],"abstain":false}\n```')
    assert parsed["targets"][0]["box"] == [0, 0, 1, 1]
    assert extract_json_object('{"abstain":true,"reason":"unclear"}')["abstain"] is True
    monkeypatch.setenv("DEEPINFRA_API_KEY", "test-only")
    spec = resolve_provider("deepinfra", "Qwen/Qwen2.5-VL-72B-Instruct")
    assert spec.provider == "deepinfra"
    assert spec.model == "Qwen/Qwen2.5-VL-72B-Instruct"
    assert spec.api_key == "test-only"
    assert "deepinfra" in spec.endpoint
    assert "grok-4.7" in DEFAULT_MODELS


@pytest.mark.parametrize("runner", [run_f4_vlm, run_f5_agentic], ids=["f4", "f5"])
@pytest.mark.parametrize(("provider", "model"), [
    ("local", "/opt/models/custom-vlm"),
    ("xai-oauth", "grok-4.7"),
])
def test_runner_forwards_explicit_provider_and_model(runner, provider, model, tmp_path, monkeypatch):
    captured = {}

    def fake_resolve_provider(provider_arg, model_arg="", endpoint=None, api_key=None, config_path=None):
        captured.update(provider=provider_arg, model=model_arg, endpoint=endpoint,
                        api_key=api_key, config_path=config_path)
        return run_f4_vlm.ModelSpec(provider_arg, model_arg, endpoint or "http://test.invalid/v1",
                                    api_key or "")

    monkeypatch.setattr(runner, "resolve_provider", fake_resolve_provider)
    monkeypatch.setattr(runner, "resolve_served_local_model", lambda spec: spec)
    ground_truth = tmp_path / "ground_truth.jsonl"
    ground_truth.write_text("", encoding="utf-8")
    output = tmp_path / "predictions.jsonl"

    result = runner.main(["--ground-truth", str(ground_truth), "--corpus-dir", str(tmp_path),
                          "--output", str(output), "--provider", provider, "--model", model])

    assert result == 0
    assert captured["provider"] == provider
    assert captured["model"] == model


def test_agent_preview_commit_abstain_and_quarantine():
    state = AgentState()
    action, state = apply_agent_action(state, {"action": "preview_cut", "box": [0, 0, 0.5, 1]})
    assert action == "preview_cut" and state.corrections == 1
    action, state = apply_agent_action(state, {"action": "commit_cut", "targets": [{"target_page": 1, "box": [0, 0, 0.5, 1]}]})
    assert action == "commit"
    action, state = apply_agent_action(AgentState(), {"action": "abstain", "reason": "x"})
    assert action == "abstain"
    action, state = apply_agent_action(AgentState(corrections=2), {"action": "preview_cut", "box": [0, 0, 1, 1]})
    assert action == "quarantine"


def test_stream_audit_and_stratified_sample(tmp_path):
    fitz = pytest.importorskip("fitz")
    pdf = tmp_path / "in.pdf"
    doc = fitz.open()
    page = doc.new_page(width=200, height=100)
    page.insert_text((20, 30), "audit")
    doc.save(pdf)
    doc.close()
    result = audit_page(pdf, 1, [0.0, 0.0, 0.5, 1.0])
    assert result["content_sha256_equal"] is True
    assert result["image_sha256_equal"] is True
    assert result["cropbox_changed"] is True
    rows = [{"class": c, "work_id": c, "source_page": 1} for c in
            ("1->1", "2->1", "2->1 (90°)", "4->1")]
    assert len(select_audit_rows(rows, per_class=1)) == 4


def test_statistics_bootstrap_mcnemar_and_pareto():
    assert kendall_tau([1, 2, 3], [1, 2, 3]) == 1.0
    assert exact_mcnemar(10, 0) == pytest.approx(2 / 2**10)
    rng = np.random.default_rng(SEED)
    interval = work_bootstrap({"a": [1, 0], "b": [1, 1]}, iterations=100, rng=rng)
    assert interval["iterations"] == 100
    assert 0 <= interval["low"] <= interval["high"] <= 1
    front = pareto_front([{"run": "a", "cost": 1, "latency": 2, "bclr": 0},
                          {"run": "b", "cost": 2, "latency": 3, "bclr": 0},
                          {"run": "c", "cost": 0, "latency": 9, "bclr": 1}])
    assert [x["run"] for x in front] == ["a"]


def test_evaluation_em_rotation_latency_and_cost():
    gt = {"class": "1->1", "work_id": "w", "source_page": 1,
          "targets": [{"target_page": 1, "box": [0, 0, 1, 1], "cut_rotation": 0, "rotation": 0}]}
    pred = {"class": "1->1", "work_id": "w", "source_page": 1, "latency_seconds": 2,
            "cost_usd": 0.01, "predictions": [{"target_page": 1, "box": [0, 0, 1, 1],
                                               "cut_rotation": 0, "rotation": 0}]}
    result = evaluate_rows([gt], [pred])
    assert result["targets"] == 1 and result["em_split"] == 1.0
    assert result["bclr"] == 0.0 and result["p50_latency_seconds"] == 2
    assert result["cost_per_target_usd"] == pytest.approx(0.01)


def test_pod_pins_normalization_and_plan():
    assert CANDIDATES["doclayout-yolo"]["revision"] == "8c3299a30b8ff29a1503c4431b035b93220f7b11"
    for name in ("marker-surya", "mineru", "paddleocr-vl"):
        assert CANDIDATES[name]["version"]
    assert CANDIDATES["docling"]["version"] is None  # must be pinned explicitly at execution
    document = {"width": 200, "height": 100,
                "pages": [{"target_page": 1, "bbox": [0, 0, 100, 100], "rotation": 0}]}
    normalized = normalize_prediction_document(document)
    assert normalized[0]["box"] == [0.0, 0.0, 0.5, 1.0]
    plan = pod_plan(["doclayout-yolo"], "jsonl-output")
    assert plan["mode"] == "plan" and plan["seed"] == SEED
    docling = pod_plan(["docling"], package_versions={"docling": "test-pin"})
    assert docling["candidates"][0]["version"] == "test-pin"
    assert docling["candidates"][0]["immutable_version_supplied"] is True


def test_local_request_shape_and_token_cost():
    from run_f4_vlm import ModelSpec, request_chat, usage_cost
    captured = {}
    def transport(request, messages, payload):
        captured.update(payload)
        return 200, {"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}],
                     "usage": {"prompt_tokens": 100, "completion_tokens": 20}}, 1.25
    request = ModelRequest(ModelSpec("local", "Qwen4-35B-A3B", "http://127.0.0.1:8082/v1", ""),
                           False, input_cost_per_million=1.0, output_cost_per_million=2.0)
    response = request_chat(request, [{"role": "user", "content": "x"}], transport)
    assert captured["seed"] == SEED
    assert captured["chat_template_kwargs"] == {"enable_thinking": False}
    cost, usage = usage_cost(response, request)
    assert cost == pytest.approx(0.00014) and usage["total_tokens"] == 120


@pytest.mark.parametrize(("provider", "model", "entries", "expected_endpoint", "expected_key"), [
    ("xai-oauth", "grok-4.7",
     [{"access_token": "xai-test-token", "base_url": "https://xai.test/v1"}],
     "https://xai.test/v1", "xai-test-token"),
    ("minimax-oauth", "MiniMax-M4",
     [{"access_token": "minimax-test-token", "base_url": "https://minimax.test/anthropic"}],
     "https://minimax.test/anthropic", "minimax-test-token"),
    ("nous", "z-ai/glm-5.4",
     [{"access_token": "unused-oauth-token", "base_url": "https://unused.test/v1"},
      {"agent_key": "nous-test-key", "inference_base_url": "https://nous.test/v1"}],
     "https://nous.test/v1", "nous-test-key"),
    ("google-ai-ultra", "gemini-flash-lite-latest",
     [{"access_token": "google-test-token"}],
     "https://generativelanguage.googleapis.com/v1beta/interactions:createPerUserQuota",
     "google-test-token"),
])
def test_oauth_provider_resolution_from_auth(provider, model, entries, expected_endpoint,
                                             expected_key, monkeypatch):
    import preflight_capabilities as preflight
    auth = {"credential_pool": {provider: entries}}
    monkeypatch.setattr(preflight, "load_hermes", lambda: (auth, {}, {}))

    spec = resolve_provider(provider, model)

    assert spec.provider == provider
    assert spec.model == model
    assert spec.endpoint == expected_endpoint
    assert spec.api_key == expected_key


@pytest.mark.parametrize("provider", ["xai-oauth", "minimax-oauth", "nous", "google-ai-ultra"])
def test_oauth_request_dialect_headers_response_and_cost(provider, monkeypatch):
    from run_f4_vlm import ModelSpec, request_chat, usage_cost
    endpoints = {
        "xai-oauth": "https://xai.test/v1",
        "minimax-oauth": "https://minimax.test/anthropic",
        "nous": "https://nous.test/v1",
        "google-ai-ultra": "https://generativelanguage.googleapis.com/v1beta/interactions:createPerUserQuota",
    }
    response_data = {
        "xai-oauth": {"choices": [{"message": {"content": "xai"}, "finish_reason": "stop"}],
                      "usage": {"prompt_tokens": 11, "completion_tokens": 3}},
        "nous": {"choices": [{"message": {"content": "nous"}, "finish_reason": "stop"}],
                 "usage": {"prompt_tokens": 11, "completion_tokens": 3}},
        "minimax-oauth": {"content": [{"type": "text", "text": "mini"}, {"type": "text", "text": "max"}],
                          "stop_reason": "end_turn", "usage": {"input_tokens": 11, "output_tokens": 3}},
        "google-ai-ultra": {"steps": [{"type": "model_output", "content": [
                            {"type": "text", "text": "gemini"}]}],
                            "usage": {"input_tokens": 11, "output_tokens": 3}},
    }
    captured = {}

    class FakeResponse:
        status = 200
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self):
            return json.dumps(response_data[provider]).encode("utf-8")

    def fake_urlopen(http_request, timeout):
        captured["url"] = http_request.full_url
        captured["headers"] = {key.lower(): value for key, value in http_request.header_items()}
        captured["payload"] = json.loads(http_request.data.decode("utf-8"))
        captured["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setattr(run_f4_vlm.urllib.request, "urlopen", fake_urlopen)
    spec = ModelSpec(provider, "test-model", endpoints[provider], "test-token")
    model_request = ModelRequest(spec, False, timeout=12, max_tokens=99,
                                 input_cost_per_million=2, output_cost_per_million=4)
    messages = [{"role": "user", "content": [
        {"type": "text", "text": "inspect"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,VEVTVA=="}},
    ]}]

    response = request_chat(model_request, messages)
    payload = captured["payload"]
    headers = captured["headers"]
    image = messages[0]["content"][1]["image_url"]["url"]
    if provider == "minimax-oauth":
        assert captured["url"] == endpoints[provider] + "/v1/messages"
        assert payload["messages"][0]["content"][1] == {
            "type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "VEVTVA=="}}
        assert headers["x-api-key"] == "test-token"
        assert headers["anthropic-version"] == "2023-06-01"
        assert response["content"] == "mini max"
        assert response["finish_reason"] == "end_turn"
    elif provider == "google-ai-ultra":
        assert captured["url"] == endpoints[provider]
        assert payload["input"][0]["content"][1] == {
            "type": "image", "mime_type": "image/png", "data": "VEVTVA=="}
        assert payload["generation_config"] == {"max_output_tokens": 99}
        assert response["content"] == "gemini"
    else:
        assert captured["url"] == endpoints[provider] + "/chat/completions"
        assert payload["messages"] == messages
        assert payload["seed"] == SEED
        assert response["content"] == provider.split("-")[0]
        if provider == "xai-oauth":
            assert headers["x-xai-token-auth"] == "xai-grok-cli"
            assert headers["x-grok-client-mode"] == "headless"
    assert image.startswith("data:image/png;base64,")
    assert headers["authorization"] == "Bearer test-token"
    assert captured["timeout"] == 12
    cost, usage = usage_cost(response, model_request)
    assert usage["prompt_tokens"] == 11
    assert usage["completion_tokens"] == 3
    assert cost == pytest.approx((11 * 2 + 3 * 4) / 1_000_000)
