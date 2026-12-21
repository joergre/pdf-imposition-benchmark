from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import sys
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))

import run_f4_vlm  # noqa: E402
import pod_adapter  # noqa: E402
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
from run_f2_f3_pod import (CANDIDATES, execute_adapter, normalize_prediction_document,  # noqa: E402
                           pod_plan)
import run_f2_f3_pod  # noqa: E402
import evaluate_part2  # noqa: E402
import analyze_margin_effect  # noqa: E402
import render_comparison_figure  # noqa: E402
import build_morning_pack  # noqa: E402


@pytest.mark.parametrize("shadow", [False, True], ids=["white_gutter", "fold_shadow"])
def test_f6_asymmetric_two_up_split_uses_gutter_not_midpoint(shadow):
    import run_f6_cascade

    image = np.full((200, 200), 255, dtype=np.uint8)
    for y in range(20, 180, 8):
        image[y:y + 3, 16:110] = 0
        image[y:y + 3, 136:190] = 0
    if shadow:
        image[10:190, 120:126] = 90
    targets = [{"target_page": 1, "cut_rotation": 0, "rotation": 0},
               {"target_page": 2, "cut_rotation": 0, "rotation": 0}]

    result = run_f6_cascade.cascade_geometry(image, "2->1", targets)

    assert result["split_axes"]["x"] == pytest.approx(0.615, abs=0.005)
    assert result["predictions"][0]["box"] == [0.0, 0.0, result["split_axes"]["x"], 1.0]
    assert result["predictions"][1]["box"] == [result["split_axes"]["x"], 0.0, 1.0, 1.0]
    assert result["abstained"] is False and result["quarantined"] is False


def test_f6_ink_gate_quarantines_text_but_not_homogeneous_fold_shadow():
    import run_f6_cascade

    geometry = {"class": "2->1", "split_axes": {"x": 0.5},
                "predictions": [{"target_page": 1, "box": [0.0, 0.0, 0.5, 1.0]}]}
    shadow = np.full((200, 200), 255, dtype=np.uint8)
    shadow[10:190, 97:103] = 70
    assert run_f6_cascade.apply_ink_veto(shadow, geometry)["quarantined"] is False

    text = np.full((200, 200), 255, dtype=np.uint8)
    for y in range(20, 180, 8):
        text[y:y + 3, 80:120] = 0
    result = run_f6_cascade.apply_ink_veto(text, geometry)
    assert result["abstained"] is True
    assert result["quarantined"] is True
    assert result["abstain_reason"] == "ink_collision_gate"
    assert result["predictions"] == []


def test_f6_topology_schema_is_compact_and_rejects_boxes():
    import run_f6_cascade

    parsed = run_f6_cascade.parse_topology_response(
        '{"split_class":"2->1_rot90","page_rotations":[90,90],"reading_order":[7,8]}')
    assert parsed["split_class"] == "2->1_rot90"
    assert parsed["targets"] == [
        {"target_page": 7, "cut_rotation": 270, "rotation": 90},
        {"target_page": 8, "cut_rotation": 270, "rotation": 90},
    ]
    with pytest.raises(run_f6_cascade.TopologySchemaError):
        run_f6_cascade.parse_topology_response(
            '{"split_class":"2->1","page_rotations":[0,0],"reading_order":[1,2],"box":[0,0,1,1]}')


def test_f6_offline_topology_jsonl_recomputes_one_up_and_keeps_abstentions(tmp_path):
    import run_f6_cascade
    from PIL import Image

    image_dir = tmp_path / "images"
    image_dir.mkdir()
    Image.new("L", (200, 200), 255).save(image_dir / "work_p0001.png")
    Image.new("L", (200, 200), 255).save(image_dir / "work_p0002.png")
    ground_truth = tmp_path / "gt.jsonl"
    rows = [
        {"class": "1->1", "work_id": "work", "source_page": page, "quell_pdf_sha256": "unused",
         "targets": [{"target_page": 1, "box": [0, 0, 1, 1], "cut_rotation": 0, "rotation": 0}]}
        for page in (1, 2)
    ]
    ground_truth.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    topology = tmp_path / "topology.jsonl"
    topology.write_text("".join(json.dumps(row) + "\n" for row in [
        {"work_id": "work", "source_page": 1, "model": "source-vlm", "thinking": False,
         "predictions": [{"target_page": 1, "box": [0.2, 0.2, 0.4, 0.4],
                          "cut_rotation": 0, "rotation": 0}]},
        {"work_id": "work", "source_page": 2, "model": "source-vlm", "thinking": False,
         "abstained": True, "abstain_reason": "model abstained", "predictions": []},
    ]), encoding="utf-8")
    output = tmp_path / "f6.jsonl"

    assert run_f6_cascade.main(["--ground-truth", str(ground_truth), "--corpus-dir", str(tmp_path),
                                "--output", str(output), "--image-dir", str(image_dir),
                                "--topo-source", "jsonl", "--topology-jsonl", str(topology)]) == 0
    records = read_jsonl(output)
    assert records[0]["method"] == "F6" and records[0]["model"] == "source-vlm"
    assert records[0]["predictions"][0]["box"] == [0.0, 0.0, 1.0, 1.0]
    assert records[0]["abstained"] is False and records[0]["quarantined"] is False
    assert records[1]["abstained"] is True and records[1]["predictions"] == []
    assert records[1]["abstain_reason"] == "model abstained"


def test_f6_offline_topology_keeps_two_up_class_for_blank_slot():
    import run_f6_cascade

    topology = run_f6_cascade.topology_from_record({
        "class": "2->1", "work_id": "w", "source_page": 1,
        "predictions": [{"target_page": 7, "box": [0.1, 0.0, 0.5, 1.0],
                         "cut_rotation": 0, "rotation": 0}],
    })
    image = np.full((200, 200), 255, dtype=np.uint8)
    for y in range(20, 180, 8):
        image[y:y + 3, 16:110] = 0
        image[y:y + 3, 136:190] = 0

    result = run_f6_cascade.cascade_geometry(image, topology["split_class"], topology["targets"])

    assert topology["split_class"] == "2->1"
    assert len(result["predictions"]) == 1
    assert result["predictions"][0]["box"] == [0.0, 0.0, result["split_axes"]["x"], 1.0]


def test_f6_blank_second_slot_uses_centered_page_geometry():
    import run_f6_cascade

    image = np.full((200, 200), 255, dtype=np.uint8)
    for y in range(20, 180, 8):
        image[y:y + 3, 40:110] = 0
    targets = [{"target_page": 7, "cut_rotation": 0, "rotation": 0}]

    result = run_f6_cascade.cascade_geometry(image, "2->1", targets)

    assert result["split_axes"]["x"] == pytest.approx(0.625, abs=0.005)
    assert result["predictions"] == [{
        "target_page": 7, "box": [0.0, 0.0, result["split_axes"]["x"], 1.0],
        "rotation": 0, "cut_rotation": 0, "abstain": False,
    }]


def test_f6_vlm_schema_error_is_quarantined(tmp_path, monkeypatch):
    import run_f6_cascade

    ground_truth = _f4_cli_fixture(tmp_path)
    monkeypatch.setattr(run_f6_cascade, "resolve_provider",
                        lambda *args, **kwargs: run_f6_cascade.ModelSpec(
                            "local", "test-model", "http://test.invalid/v1", ""))
    monkeypatch.setattr(run_f6_cascade, "resolve_served_local_model", lambda spec: spec)
    monkeypatch.setattr(run_f6_cascade, "request_chat", lambda request, messages: {
        "content": '{"split_class":"1->1","page_rotations":[0],"reading_order":[1],"box":[0,0,1,1]}',
        "latency_seconds": 0.1, "usage": {}, "http_status": 200, "finish_reason": "stop",
        "reasoning_content": "",
    })
    output = tmp_path / "f6-vlm.jsonl"

    assert run_f6_cascade.main(["--ground-truth", str(ground_truth), "--corpus-dir", str(tmp_path),
                                "--output", str(output), "--topo-source", "vlm", "--provider", "local",
                                "--model", "test-model", "--no-vlm-ruler"]) == 0
    record = read_jsonl(output)[0]
    assert record["abstained"] is True and record["quarantined"] is True
    assert record["abstain_reason"] == "vlm_schema_error"
    assert record["predictions"] == []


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


def test_evaluation_em_sheet_requires_every_target_on_the_source_sheet():
    gt = {"class": "2->1", "work_id": "w", "source_page": 1,
          "targets": [
              {"target_page": 1, "box": [0, 0, 0.5, 1], "cut_rotation": 0, "rotation": 0},
              {"target_page": 2, "box": [0.5, 0, 1, 1], "cut_rotation": 0, "rotation": 0},
          ]}
    pred = {"class": "2->1", "work_id": "w", "source_page": 1,
            "predictions": [
                {"target_page": 1, "box": [0, 0, 0.5, 1], "cut_rotation": 0, "rotation": 0},
                {"target_page": 2, "box": [0.5, 0, 0.75, 1], "cut_rotation": 0, "rotation": 0},
            ]}
    result = evaluate_rows([gt], [pred])
    assert result["sheets"] == 1
    assert result["em_split"] == 0.5
    assert result["em_sheet"] == 0.0
    assert result["em_sheet_work_bootstrap_95"]["iterations"] == 2000
    assert result["em_sheet_work_bootstrap_95"]["works"] == 1
    assert result["em_sheet_work_bootstrap_95"]["cluster_mean"] == 0.0


@pytest.mark.parametrize(("predicted_pages", "expected"), [
    ([1, 2], 1.0),
    ([1], 0.0),
    ([1, 2, 3], 0.0),
    ([1, 1], 0.0),
], ids=["exact", "missing", "unexpected", "duplicate"])
def test_evaluation_em_sheet_requires_exact_unique_target_page_set(predicted_pages, expected):
    gt = {"class": "2->1", "work_id": "w", "source_page": 1,
          "targets": [
              {"target_page": 1, "box": [0, 0, 0.5, 1], "cut_rotation": 0, "rotation": 0},
              {"target_page": 2, "box": [0.5, 0, 1, 1], "cut_rotation": 0, "rotation": 0},
          ]}
    boxes = {1: [0, 0, 0.5, 1], 2: [0.5, 0, 1, 1], 3: [0, 0, 1, 1]}
    pred = {"class": "2->1", "work_id": "w", "source_page": 1,
            "predictions": [{"target_page": page, "box": boxes[page], "cut_rotation": 0, "rotation": 0}
                            for page in predicted_pages]}
    assert evaluate_rows([gt], [pred])["em_sheet"] == expected


def test_evaluation_committed_metrics_use_only_released_ground_truth_sheets():
    ground_truth = [
        {"class": "1->1", "work_id": "w", "source_page": page,
         "targets": [{"target_page": 1, "box": [0, 0, 1, 1], "cut_rotation": 0, "rotation": 0}]}
        for page in range(1, 5)
    ]

    def prediction(page, box=None, **flags):
        return {"class": "1->1", "work_id": "w", "source_page": page,
                "predictions": [{"target_page": 1, "box": box or [0, 0, 1, 1],
                                 "cut_rotation": 0, "rotation": 0}], **flags}

    rows = [prediction(1), prediction(2, [0, 0, 0.5, 1]),
            prediction(3, abstained=True), prediction(4, quarantined=True)]
    result = evaluate_rows(ground_truth, rows)
    assert result["sheets"] == 4
    assert result["abstention_rate"] == 0.25
    assert result["quarantine_rate"] == 0.25
    assert result["em_split"] == 0.75
    assert result["em_sheet"] == 0.75
    assert result["bclr"] == 0.25
    assert result["committed_sheets"] == 2
    assert result["em_split_committed"] == 0.5
    assert result["em_sheet_committed"] == 0.5
    assert result["bclr_committed"] == 0.5

    empty = evaluate_rows(ground_truth, [prediction(1, abstained=True)])
    assert empty["committed_sheets"] == 0
    assert empty["em_split_committed"] is None
    assert empty["em_sheet_committed"] is None
    assert empty["bclr_committed"] is None


def test_sheet_mcnemar_pairs_identical_source_sheets_and_is_reported(tmp_path):
    ground_truth = [
        {"class": "1->1", "work_id": "w", "source_page": page,
         "targets": [{"target_page": 1, "box": [0, 0, 1, 1], "cut_rotation": 0, "rotation": 0}]}
        for page in range(1, 5)
    ]

    def prediction(page, exact):
        return {"class": "1->1", "work_id": "w", "source_page": page,
                "predictions": [{"target_page": 1, "box": [0, 0, 1, 1] if exact else [0, 0, 0.5, 1],
                                 "cut_rotation": 0, "rotation": 0}]}

    baseline_rows = [prediction(1, True), prediction(2, False), prediction(3, False)]
    candidate_rows = [prediction(1, False), prediction(2, True), prediction(3, True), prediction(4, True)]
    gt_path = tmp_path / "gt.jsonl"
    baseline_path = tmp_path / "f0.jsonl"
    candidate_path = tmp_path / "candidate.jsonl"
    for path, rows in ((gt_path, ground_truth), (baseline_path, baseline_rows), (candidate_path, candidate_rows)):
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    output_json = tmp_path / "report.json"
    output_md = tmp_path / "report.md"
    assert evaluate_part2.main(["--ground-truth", str(gt_path),
                                "--predictions", f"f0={baseline_path}",
                                "--predictions", f"candidate={candidate_path}",
                                "--output-json", str(output_json), "--output-md", str(output_md)]) == 0
    report = json.loads(output_json.read_text(encoding="utf-8"))
    candidate = next(run for run in report["runs"] if run["name"] == "candidate")
    assert candidate["mcnemar_sheet_vs_best_f0_f1"] == {
        "baseline": "f0", "paired_sheets": 3, "b": 2, "c": 1, "p_exact": 1.0,
    }
    assert "mcnemar_vs_best_f0_f1" in candidate
    markdown = output_md.read_text(encoding="utf-8")
    assert "## Sheet-level McNemar" in markdown
    assert "| candidate | f0 | 3 | 2 | 1 | 1.0 |" in markdown
    assert "Box Content Loss Rate, geometric inclusion < 0.98" in markdown
    assert "| Run | Targets | Sheets | EM split | EM sheet |" in markdown
    assert "## All sheets vs committed sheets" in markdown
    assert ("| Run | Sheets | Abstention rate | Quarantine rate | EM split all | EM sheet all | BCLR all | "
            "Committed sheets | EM split committed | EM sheet committed | BCLR committed |") in markdown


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


def test_pod_adapter_expands_source_page(monkeypatch, tmp_path):
    captured = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        return SimpleNamespace(returncode=0, stdout='{"width": 1, "height": 1}', stderr="")

    monkeypatch.setattr(run_f2_f3_pod.subprocess, "run", fake_run)
    execute_adapter("adapter --pdf {pdf} --page {page} --output {output}",
                    tmp_path / "source.pdf", tmp_path / "prediction.json", 5, source_page=7)
    assert captured["command"] == [
        "adapter", "--pdf", str(tmp_path / "source.pdf"), "--page", "7",
        "--output", str(tmp_path / "prediction.json"),
    ]


def test_pod_resume_skips_existing_work_page_model(monkeypatch, tmp_path, capsys):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    pdf = corpus / "work.pdf"
    pdf.write_bytes(b"test-pdf")
    row = {"class": "2->1", "work_id": "work", "source_page": 3,
           "quell_pdf_sha256": hashlib.sha256(pdf.read_bytes()).hexdigest()}
    ground_truth = tmp_path / "ground_truth.jsonl"
    ground_truth.write_text(json.dumps(row) + "\n", encoding="utf-8")
    output_dir = tmp_path / "output"
    output_dir.mkdir()
    output = output_dir / "doclayout-yolo.jsonl"
    existing = {"work_id": "work", "source_page": 3,
                "model": CANDIDATES["doclayout-yolo"]["model"]}
    output.write_text(json.dumps(existing) + "\n", encoding="utf-8")

    def unexpected_adapter_call(*args, **kwargs):
        raise AssertionError("resume must not invoke the adapter")

    monkeypatch.setattr(run_f2_f3_pod, "execute_adapter", unexpected_adapter_call)
    result = run_f2_f3_pod.main([
        "--ground-truth", str(ground_truth), "--corpus-dir", str(corpus),
        "--output-dir", str(output_dir), "--candidate", "doclayout-yolo",
        "--command", "doclayout-yolo=adapter {pdf} {page} {output}",
        "--execute", "--resume",
    ])
    assert result == 0
    assert len(output.read_text(encoding="utf-8").splitlines()) == 1
    assert '"status": "resumed"' in capsys.readouterr().out


def test_normalize_prediction_document_accepts_normalized_targets():
    document = {"width": 200, "height": 100, "coordinate_system": "normalized",
                "targets": [{"bbox": [-0.1, 0.25, 0.5, 1.1],
                             "cut_rotation": 450, "rotation": -90}]}
    assert normalize_prediction_document(document) == [{
        "target_page": 1, "box": [0.0, 0.25, 0.5, 1.0],
        "cut_rotation": 90, "rotation": 270, "abstain": False,
    }]


def test_pod_adapter_orders_full_width_header_then_columns():
    boxes = [[550, 150, 950, 750], [50, 450, 450, 750],
             [0, 0, 1000, 100], [50, 150, 450, 400]]
    assert pod_adapter.prediction_document((1000, 800), boxes) == {
        "width": 1000, "height": 800,
        "pages": [{"target_page": 1, "box": [0.0, 0.0, 1000.0, 100.0]},
                  {"target_page": 2, "box": [50.0, 150.0, 450.0, 400.0]},
                  {"target_page": 3, "box": [50.0, 450.0, 450.0, 750.0]},
                  {"target_page": 4, "box": [550.0, 150.0, 950.0, 750.0]}],
    }


def test_doclayout_yolo_uses_pinned_checkpoint(monkeypatch):
    calls = {}

    class FakeYOLO:
        def __init__(self, checkpoint):
            calls["checkpoint"] = checkpoint

        def predict(self, image, **kwargs):
            calls["predict"] = (image, kwargs)
            return [SimpleNamespace(boxes=SimpleNamespace(
                xyxy=SimpleNamespace(tolist=lambda: [[1, 2, 30, 40]])))]

    def fake_download(**kwargs):
        calls["download"] = kwargs
        return "/tmp/model.pt"

    monkeypatch.setitem(sys.modules, "huggingface_hub", SimpleNamespace(hf_hub_download=fake_download))
    monkeypatch.setitem(sys.modules, "doclayout_yolo", SimpleNamespace(YOLOv10=FakeYOLO))
    image = SimpleNamespace(size=(200, 100))
    assert pod_adapter.predict_doclayout_yolo(image) == [[1.0, 2.0, 30.0, 40.0]]
    assert calls["download"] == {
        "repo_id": "juliozhao/DocLayout-YOLO-DocStructBench",
        "filename": "doclayout_yolo_docstructbench_imgsz1024.pt",
        "revision": "8c3299a30b8ff29a1503c4431b035b93220f7b11",
    }
    assert calls["checkpoint"] == "/tmp/model.pt"
    assert calls["predict"][1]["imgsz"] == 1024


def test_docling_converts_bottom_left_boxes_to_pixels(monkeypatch):
    from contextlib import contextmanager

    bbox = SimpleNamespace(l=10, t=90, r=90, b=40, coord_origin="BOTTOMLEFT")
    item = SimpleNamespace(prov=[SimpleNamespace(page_no=1, bbox=bbox)])
    document = SimpleNamespace(
        pages={1: SimpleNamespace(size=SimpleNamespace(width=100, height=100))},
        iterate_items=lambda: [(item, 0)],
    )
    converter = SimpleNamespace(convert=lambda path: SimpleNamespace(document=document))

    @contextmanager
    def fake_single_page_pdf(pdf, page):
        assert (pdf, page) == (Path("source.pdf"), 2)
        yield Path("single.pdf")

    monkeypatch.setitem(sys.modules, "docling.document_converter",
                        SimpleNamespace(DocumentConverter=lambda: converter))
    monkeypatch.setattr(pod_adapter, "single_page_pdf", fake_single_page_pdf)
    image = SimpleNamespace(size=(200, 200))
    assert pod_adapter.predict_docling(Path("source.pdf"), 2, image) == [[20.0, 20.0, 180.0, 120.0]]


def test_marker_surya_and_paddleocr_return_layout_boxes(monkeypatch):
    class FakeLayoutPredictor:
        def __call__(self, images):
            return [SimpleNamespace(bboxes=[SimpleNamespace(bbox=[5, 6, 70, 80])])]

    monkeypatch.setitem(sys.modules, "surya.layout", SimpleNamespace(LayoutPredictor=FakeLayoutPredictor))
    image = SimpleNamespace(size=(200, 100))
    assert pod_adapter.predict_marker_surya(image) == [[5.0, 6.0, 70.0, 80.0]]

    result = SimpleNamespace(json={"res": {"parsing_res_list": [{"block_bbox": [3, 4, 50, 60]}]}})

    class FakePaddleOCRVL:
        def predict(self, value):
            assert value is image
            return [result]

    monkeypatch.setitem(sys.modules, "paddleocr", SimpleNamespace(PaddleOCRVL=FakePaddleOCRVL))
    assert pod_adapter.predict_paddleocr_vl(image) == [[3.0, 4.0, 50.0, 60.0]]


def test_pod_adapter_cli_writes_expected_json_without_gpu_imports(monkeypatch, tmp_path):
    import ast

    tree = ast.parse(Path(pod_adapter.__file__).read_text(encoding="utf-8"))
    top_level_imports = {alias.name.split(".")[0] for node in tree.body
                         if isinstance(node, (ast.Import, ast.ImportFrom)) for alias in node.names}
    assert not top_level_imports & {"doclayout_yolo", "docling", "surya", "paddleocr", "torch"}

    monkeypatch.setattr(pod_adapter, "render_page", lambda pdf, page: SimpleNamespace(size=(200, 100)))
    monkeypatch.setattr(pod_adapter, "predict_marker_surya", lambda image: [[0, 0, 100, 100]])
    output = tmp_path / "nested" / "prediction.json"
    assert pod_adapter.main(["--candidate", "marker-surya", "--pdf", "source.pdf",
                             "--page", "1", "--output", str(output)]) == 0
    assert json.loads(output.read_text(encoding="utf-8")) == {
        "width": 200, "height": 100, "pages": [{"target_page": 1, "box": [0.0, 0.0, 100.0, 100.0]}],
    }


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


def _f4_cli_fixture(tmp_path):
    fitz = pytest.importorskip("fitz")
    pdf = tmp_path / "work.pdf"
    document = fitz.open()
    page = document.new_page(width=200, height=300)
    page.insert_text((50, 100), "sample")
    document.save(pdf)
    document.close()
    row = {"class": "1->1", "work_id": "work", "source_page": 1,
           "quell_pdf_sha256": hashlib.sha256(pdf.read_bytes()).hexdigest(),
           "targets": [{"target_page": 1, "box": [0, 0, 1, 1], "cut_rotation": 0, "rotation": 0}]}
    ground_truth = tmp_path / "gt.jsonl"
    ground_truth.write_text(json.dumps(row) + "\n", encoding="utf-8")
    return ground_truth


@pytest.mark.parametrize("mode", ["default", "partition"])
def test_f4_prompt_mode_changes_only_the_partition_variant(tmp_path, monkeypatch, mode):
    ground_truth = _f4_cli_fixture(tmp_path)
    monkeypatch.setenv("BENCHMARK_COMMIT", "test-commit")
    monkeypatch.setattr(run_f4_vlm, "resolve_provider",
                        lambda *args, **kwargs: run_f4_vlm.ModelSpec("local", "test-model", "http://test.invalid/v1", ""))
    monkeypatch.setattr(run_f4_vlm, "resolve_served_local_model", lambda spec: spec)
    monkeypatch.setattr(run_f4_vlm, "request_chat", lambda request, messages: {
        "content": '{"targets":[{"target_page":1,"box":[0,0,1,1],"cut_rotation":0,"rotation":0}],"abstain":false}',
        "latency_seconds": 0.1, "usage": {}, "http_status": 200, "finish_reason": "stop",
        "reasoning_content": "",
    })
    output = tmp_path / f"{mode}.jsonl"
    result = run_f4_vlm.main(["--ground-truth", str(ground_truth), "--corpus-dir", str(tmp_path),
                              "--output", str(output), "--prompt-mode", mode])
    assert result == 0
    record = read_jsonl(output)[0]
    assert record["prompt_mode"] == mode
    if mode == "default":
        assert record["variant"] == "vlm_ruler"
        assert record["prompt_sha256"] == "bd3793d5c5ddd46ffeb462c41c04427831a7b8d401c6397e50221f02b901a5c2"
    else:
        assert record["variant"] == "vlm_ruler_partition"
        assert record["prompt_sha256"] != "bd3793d5c5ddd46ffeb462c41c04427831a7b8d401c6397e50221f02b901a5c2"


def test_topology_em_ignores_box_iou_but_requires_topology_and_rotation():
    truth = {"work_id": "w", "source_page": 1, "class": "2->1", "targets": [
        {"target_page": 1, "box": [0, 0, 0.5, 1], "cut_rotation": 270, "rotation": 90},
        {"target_page": 2, "box": [0.5, 0, 1, 1], "cut_rotation": 270, "rotation": 90},
    ]}
    prediction = {"work_id": "w", "source_page": 1, "predictions": [
        {"target_page": 1, "box": [0.02, 0.02, 0.48, 0.98], "cut_rotation": 630, "rotation": 450},
        {"target_page": 2, "box": [0.52, 0.02, 0.98, 0.98], "cut_rotation": -90, "rotation": -270},
    ]}
    assert all(box_iou(p["box"], t["box"]) < 0.90
               for p, t in zip(prediction["predictions"], truth["targets"]))
    assert analyze_margin_effect.topology_em_sheet([truth], [prediction]) == {("w", 1): 1}
    prediction["predictions"][0]["rotation"] = 0
    assert analyze_margin_effect.topology_em_sheet([truth], [prediction]) == {("w", 1): 0}


def test_real_ink_clip_distinguishes_white_margin_from_clipped_text():
    from PIL import Image, ImageDraw
    image = Image.new("L", (200, 200), 255)
    ImageDraw.Draw(image).rectangle((70, 60, 129, 139), fill=0)
    truth = {"work_id": "w", "source_page": 1, "class": "1->1", "targets": [
        {"target_page": 1, "box": [0, 0, 1, 1], "cut_rotation": 0, "rotation": 0}]}

    def prediction(box):
        return {"work_id": "w", "source_page": 1, "predictions": [
            {"target_page": 1, "box": box, "cut_rotation": 0, "rotation": 0}]}

    tight = prediction([0.30, 0.25, 0.70, 0.75])
    assert inclusion_recall(tight["predictions"][0]["box"], truth["targets"][0]["box"]) < 0.98
    tight_result = analyze_margin_effect.analyze_run([truth], [tight], lambda key: image)
    assert tight_result["real_ink_clip_rate_targets"] == 0.0
    assert tight_result["real_ink_clip_rate_sheets"] == 0.0

    clipped = prediction([0.30, 0.25, 0.50, 0.75])
    clipped_result = analyze_margin_effect.analyze_run([truth], [clipped], lambda key: image)
    assert clipped_result["real_ink_clip_rate_targets"] == 1.0
    assert clipped_result["real_ink_clip_rate_sheets"] == 1.0


def test_margin_analysis_counts_missing_duplicate_and_unexpected_targets_as_clipped():
    from PIL import Image
    truth = {"work_id": "w", "source_page": 1, "class": "1->1", "targets": [
        {"target_page": 1, "box": [0, 0, 1, 1], "cut_rotation": 0, "rotation": 0}]}
    image = Image.new("L", (100, 100), 255)
    missing = {"work_id": "w", "source_page": 1, "predictions": []}
    result = analyze_margin_effect.analyze_run([truth], [missing], lambda key: image)
    assert result["topology_em_sheet"] == 0.0
    assert result["real_ink_clip_rate_targets"] == 1.0
    duplicate_and_unexpected = {"work_id": "w", "source_page": 1, "predictions": [
        {"target_page": 1, "box": [0, 0, 1, 1], "cut_rotation": 0, "rotation": 0},
        {"target_page": 1, "box": [0, 0, 1, 1], "cut_rotation": 0, "rotation": 0},
        {"target_page": 2, "box": [0, 0, 1, 1], "cut_rotation": 0, "rotation": 0},
    ]}
    result = analyze_margin_effect.analyze_run([truth], [duplicate_and_unexpected], lambda key: image)
    assert result["topology_em_sheet"] == 0.0
    assert result["targets"] == 3
    assert result["real_ink_clipped_targets"] == 2
    assert result["real_ink_clip_rate_sheets"] == 1.0
    # Sheets without an abstention flag are committed.
    assert result["committed_sheets"] == 1
    assert result["real_ink_clip_targets_committed"] == 2
    assert result["real_ink_clip_sheets_committed"] == 1


def test_committed_ink_clip_excludes_abstained_sheets():
    from PIL import Image
    truth = {"work_id": "w", "source_page": 1, "class": "1->1", "targets": [
        {"target_page": 1, "box": [0, 0, 1, 1], "cut_rotation": 0, "rotation": 0}]}
    image = Image.new("L", (100, 100), 255)
    truths = [{**truth, "source_page": page} for page in (1, 2)]
    committed = {"work_id": "w", "source_page": 1, "abstained": False, "predictions": [
        {"target_page": 1, "box": [0, 0, 1, 1], "cut_rotation": 0, "rotation": 0}]}
    abstained = {"work_id": "w", "source_page": 2, "abstained": True, "predictions": []}
    result = analyze_margin_effect.analyze_run(truths, [committed, abstained], lambda key: image)
    assert result["sheets"] == 2 and result["committed_sheets"] == 1
    assert result["real_ink_clipped_sheets"] == 1
    assert result["real_ink_clip_sheets_committed"] == 0
    assert result["real_ink_clip_targets_committed"] == 0
    assert result["real_ink_clip_rate_sheets_committed"] == 0.0
    assert {detail["abstained"] for detail in result["details"]} == {False, True}
    markdown = analyze_margin_effect.markdown_report({"runs": [{"name": "run", **result}]})
    assert "Real ink clip targets committed" in markdown
    assert "abstained == False" in markdown


def test_forensics_classifies_fold_margin_reference_and_topology():
    import forensics_ink_clip
    from PIL import Image, ImageDraw

    truth = {"work_id": "w", "source_page": 1, "class": "2->1", "targets": [
        {"target_page": 1, "box": [0, 0, 0.6, 1], "cut_rotation": 0, "rotation": 0},
        {"target_page": 2, "box": [0.6, 0, 1, 1], "cut_rotation": 0, "rotation": 0}]}

    def clipped_targets(image, prediction):
        details = analyze_margin_effect.analyze_run([truth], [prediction], lambda key: image)["details"]
        return forensics_ink_clip.classify_sheet(truth, prediction,
                                                 [detail for detail in details if detail["real_ink_clip"]],
                                                 lambda key: image)

    fold_image = Image.new("L", (200, 200), 255)
    ImageDraw.Draw(fold_image).rectangle((20, 20, 179, 179), outline=0, width=2)
    fold_prediction = {"work_id": "w", "source_page": 1, "abstained": False, "split_class": "2->1",
                       "split_axes": {"x": 0.5}, "predictions": [
                           {"target_page": 1, "box": [0, 0, 0.5, 1], "cut_rotation": 0, "rotation": 0},
                           {"target_page": 2, "box": [0.5, 0, 1, 1], "cut_rotation": 0, "rotation": 0}]}
    fold_sheet = clipped_targets(fold_image, fold_prediction)
    assert fold_sheet["cause"] == forensics_ink_clip.CAUSE_FOLD
    assert fold_sheet["axis_deltas"] == {"x": -0.1}

    marginal_image = Image.new("L", (200, 200), 255)
    ImageDraw.Draw(marginal_image).rectangle((2, 90, 10, 110), fill=0)
    marginal_prediction = {"work_id": "w", "source_page": 1, "abstained": False, "split_class": "2->1",
                           "split_axes": {"x": 0.6}, "predictions": [
                               {"target_page": 1, "box": [0.02, 0, 0.6, 1], "cut_rotation": 0, "rotation": 0},
                               {"target_page": 2, "box": [0.6, 0, 1, 1], "cut_rotation": 0, "rotation": 0}]}
    assert clipped_targets(marginal_image, marginal_prediction)["cause"] == forensics_ink_clip.CAUSE_MARGINAL

    reference_image = Image.new("L", (200, 200), 255)
    ImageDraw.Draw(reference_image).rectangle((5, 5, 70, 195), fill=0)
    reference_prediction = {"work_id": "w", "source_page": 1, "abstained": False, "split_class": "2->1",
                            "split_axes": {"x": 0.6}, "predictions": [
                                {"target_page": 1, "box": [0.25, 0, 0.6, 1], "cut_rotation": 0, "rotation": 0},
                                {"target_page": 2, "box": [0.6, 0, 1, 1], "cut_rotation": 0, "rotation": 0}]}
    assert clipped_targets(reference_image, reference_prediction)["cause"] == forensics_ink_clip.CAUSE_REFERENCE

    topology_prediction = {"work_id": "w", "source_page": 1, "abstained": False, "split_class": "1->1",
                           "split_axes": {}, "predictions": [
                               {"target_page": 1, "box": [0, 0, 1, 1], "cut_rotation": 0, "rotation": 0}]}
    topology_sheet = clipped_targets(fold_image, topology_prediction)
    assert topology_sheet["cause"] == forensics_ink_clip.CAUSE_TOPOLOGY
    assert "missing_target_page_2" in topology_sheet["topology_issues"]

    abstained_prediction = {"work_id": "w", "source_page": 1, "abstained": True,
                            "abstain_reason": "ink_collision_gate", "predictions": []}
    abstained_sheet = clipped_targets(fold_image, abstained_prediction)
    assert abstained_sheet["cause"] == forensics_ink_clip.CAUSE_ABSTAINED
    assert abstained_sheet["abstained"] is True


def test_error_decomposition_separates_abstention_switches_from_real_changes(tmp_path):
    import decompose_part2_errors
    from PIL import Image, ImageDraw

    truth = {"work_id": "w", "source_page": 1, "class": "2->1", "targets": [
        {"target_page": 1, "box": [0, 0, 0.6, 1], "cut_rotation": 0, "rotation": 0},
        {"target_page": 2, "box": [0.6, 0, 1, 1], "cut_rotation": 0, "rotation": 0}]}
    ground_truth = [{**truth, "source_page": page} for page in (1, 2, 3)]
    image = Image.new("L", (200, 200), 255)
    ImageDraw.Draw(image).rectangle((20, 20, 179, 179), outline=0, width=2)

    def row(page, boxes, abstained=False, split_class="2->1", split_axes=None):
        return {"work_id": "w", "source_page": page, "abstained": abstained, "split_class": split_class,
                "split_axes": split_axes or {}, "predictions": [] if abstained else [
                    {"target_page": index + 1, "box": box, "cut_rotation": 0, "rotation": 0}
                    for index, box in enumerate(boxes)]}

    exact = [[0, 0, 0.6, 1], [0.6, 0, 1, 1]]
    shifted = [[0, 0, 0.5, 1], [0.5, 0, 1, 1]]
    baseline_rows = [row(1, exact), row(2, exact), row(3, exact)]
    candidate_rows = [row(1, exact, abstained=True), row(2, shifted, split_axes={"x": 0.5}),
                      row(3, exact, split_axes={"x": 0.6})]
    for name, rows in (("gt", ground_truth), ("baseline", baseline_rows), ("candidate", candidate_rows)):
        (tmp_path / f"{name}.jsonl").write_text("".join(json.dumps(item) + "\n" for item in rows),
                                                encoding="utf-8")
    image_dir = tmp_path / "images"
    image_dir.mkdir()
    for page in (1, 2, 3):
        image.save(image_dir / f"w_p{page:04d}.png")

    pair = decompose_part2_errors.decompose_pair(
        "f4b_vs_f6", tmp_path / "baseline.jsonl", tmp_path / "candidate.jsonl", ground_truth,
        analyze_margin_effect.SheetImageLoader(tmp_path, image_dir))
    assert pair["paired_sheets"] == 3
    assert pair["abstention_only_clip_switches"]["count"] == 1
    assert pair["abstention_only_clip_switches"]["sheets"][0]["source_page"] == 1
    worsened = pair["committed_clip_changes"]["worsened"]
    assert len(worsened) == 1 and worsened[0]["source_page"] == 2
    assert worsened[0]["candidate"]["mechanism"] == decompose_part2_errors.MECHANISM_GUTTER
    assert pair["committed_clip_changes"]["improved"] == []
    assert pair["committed_clip_changes"]["unchanged"] == 1
    assert pair["em_sheet"]["c"] == 2 and pair["em_sheet"]["b"] == 0
    assert pair["baseline"] == "baseline.jsonl"
    assert "home" not in json.dumps(pair)

    output_json, output_md = tmp_path / "decomposition.json", tmp_path / "decomposition.md"
    assert decompose_part2_errors.main([
        "--ground-truth", str(tmp_path / "gt.jsonl"), "--corpus-dir", str(tmp_path),
        "--image-dir", str(image_dir),
        "--pair", f"f4b_vs_f6={tmp_path / 'baseline.jsonl'},{tmp_path / 'candidate.jsonl'}",
        "--output-json", str(output_json), "--output-md", str(output_md)]) == 0
    report = json.loads(output_json.read_text(encoding="utf-8"))
    assert report["pairs"][0]["abstention_only_clip_switches"]["count"] == 1
    assert "nur** wegen `abstained=True`" in output_md.read_text(encoding="utf-8")


def test_cropbox_audit_covers_every_sheet_of_one_document(tmp_path):
    fitz = pytest.importorskip("fitz")
    from audit_cropbox_invariance import audit_pages, select_all_rows, summarize
    document = fitz.open()
    for page_number in range(3):
        page = document.new_page(width=200, height=100)
        page.insert_text((20, 30), f"sheet {page_number}")
    document.save(tmp_path / "in.pdf")
    document.close()
    results = audit_pages(tmp_path / "in.pdf", [(1, [0.0, 0.0, 0.5, 1.0]), (2, [0.0, 0.0, 1.0, 1.0]),
                                                (3, [0.0, 0.0, 0.5, 1.0])])
    summary = summarize(results)
    assert summary["audited"] == 3
    assert summary["content_identical"] == 3 and summary["images_identical"] == 3
    assert summary["mutations"] == 0 and summary["mediabox_unchanged"] == 3
    assert summary["cropbox_changed"] == 2
    assert summary["rotate_changed"] == 0
    rows = [{"class": "1->1", "work_id": "w", "source_page": page, "targets": []} for page in (3, 1, 1, 2)]
    assert [row["source_page"] for row in select_all_rows(rows)] == [1, 2, 3]


def test_cloud_token_summary_keeps_zero_and_missing_usage_visible(tmp_path):
    import summarize_cloud_tokens
    rows = [
        {"work_id": "w", "source_page": 1, "model": "gemini-4-hydrogen", "provider": "google",
         "cost_usd": 0.0, "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120,
                                    "input_cost_per_million": 0.0, "output_cost_per_million": 0.0,
                                    "provider_estimated_cost": None}},
        {"work_id": "w", "source_page": 2, "model": "gemini-4-hydrogen", "provider": "google",
         "cost_usd": 0.0},
        {"work_id": "w", "source_page": 3, "model": "gemini-4-hydrogen", "provider": "google",
         "cost_usd": 0.25, "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}},
    ]
    path = tmp_path / "run.jsonl"
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    summary = summarize_cloud_tokens.summarize_run("f4_gemini4h", path)
    assert summary["sheets"] == 3 and summary["rows_with_usage"] == 2 and summary["rows_without_usage"] == 1
    assert summary["prompt_tokens"] == 100 and summary["completion_tokens"] == 20
    assert summary["rows_with_nonzero_tokens"] == 1
    assert summary["rows_with_zero_or_missing_tokens"] == 2
    assert summary["cost_usd"] == pytest.approx(0.25)
    assert summary["rows_with_nonzero_cost"] == 1 and summary["cost_usd_all_zero"] is False
    assert "home" not in json.dumps(summary)

    output_json, output_md = tmp_path / "tokens.json", tmp_path / "tokens.md"
    assert summarize_cloud_tokens.main(["--run", f"f4_gemini4h={path}",
                                        "--output-json", str(output_json),
                                        "--output-md", str(output_md)]) == 0
    report = json.loads(output_json.read_text(encoding="utf-8"))
    assert report["totals"]["prompt_tokens"] == 100
    assert "cost_usd = 0" in output_md.read_text(encoding="utf-8")


def test_failure_panel_selects_three_verified_cases_and_is_a_300_dpi_png(tmp_path):
    fitz = pytest.importorskip("fitz")
    from PIL import Image, ImageDraw

    document = fitz.open()
    for _page in range(3):
        document.new_page(width=200, height=300)
    document.save(tmp_path / "work.pdf")
    document.close()
    sha = hashlib.sha256((tmp_path / "work.pdf").read_bytes()).hexdigest()
    boxes = [[0.0, 0.0, 0.5, 1.0], [0.5, 0.0, 1.0, 1.0]]
    ground_truth = [{"work_id": "work", "source_page": page, "class": "2->1", "quell_pdf_sha256": sha,
                     "targets": [{"target_page": index + 1, "box": box, "cut_rotation": 0, "rotation": 0}
                                 for index, box in enumerate(boxes)]} for page in (1, 2, 3)]

    def prediction(page, predicted_boxes, abstained=False, reason="", split_class="2->1", axes=None):
        return {"work_id": "work", "source_page": page, "abstained": abstained, "quarantined": abstained,
                "abstain_reason": reason, "split_class": split_class, "split_axes": axes or {},
                "predictions": [] if abstained else [
                    {"target_page": index + 1, "box": box, "cut_rotation": 0, "rotation": 0}
                    for index, box in enumerate(predicted_boxes)]}

    exact = [[0.0, 0.0, 0.5, 1.0], [0.5, 0.0, 1.0, 1.0]]
    shifted = [[0.0, 0.0, 0.4, 1.0], [0.4, 0.0, 1.0, 1.0]]
    gemini_rows = [prediction(1, shifted, split_class="2->1", axes={"x": 0.4}),
                   prediction(2, exact, axes={"x": 0.5}),
                   prediction(3, [], True, "ink_collision_gate", "2->1", {"x": 0.4})]
    f4b_rows = [prediction(1, exact), prediction(2, exact), prediction(3, exact)]
    f6_f4b_rows = [prediction(1, exact, axes={"x": 0.5}),
                   prediction(2, shifted, axes={"x": 0.4}),
                   prediction(3, exact, axes={"x": 0.5})]
    for name, rows in (("gt", ground_truth), ("gemini", gemini_rows), ("f4b", f4b_rows),
                       ("f6f4b", f6_f4b_rows)):
        (tmp_path / f"{name}.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows),
                                                encoding="utf-8")
    image_dir = tmp_path / "images"
    image_dir.mkdir()
    image = Image.new("L", (200, 300), 255)
    ImageDraw.Draw(image).rectangle((0, 20, 199, 279), fill=0)
    for page in (1, 2, 3):
        image.save(image_dir / f"work_p{page:04d}.png")

    cases = render_comparison_figure.select_failure_cases(ground_truth, gemini_rows, f4b_rows,
                                                          f6_f4b_rows, tmp_path, image_dir)
    assert [case["kind"] for case in cases] == ["committed_ink_clip", "regression_vs_f4b",
                                                "ink_veto_quarantine"]
    assert cases[0]["metrics"]["key"] == ("work", 1)
    assert cases[1]["metrics"]["key"] == ("work", 2)
    assert cases[2]["metrics"]["key"] == ("work", 3)
    assert cases[2]["veto_boxes"] == [[0.0, 0.0, 0.4, 1.0], [0.4, 0.0, 1.0, 1.0]]
    assert cases[2]["metrics"]["clipped_dark_pixels"] > 0

    output = tmp_path / "failures.png"
    assert render_comparison_figure.main([
        "--mode", "f6_failure_cases", "--ground-truth", str(tmp_path / "gt.jsonl"),
        "--corpus-dir", str(tmp_path), "--image-dir", str(image_dir),
        "--f4b-jsonl", str(tmp_path / "f4b.jsonl"), "--f6-gemini-jsonl", str(tmp_path / "gemini.jsonl"),
        "--f6-f4b-jsonl", str(tmp_path / "f6f4b.jsonl"), "--output-png", str(output)]) == 0
    with Image.open(output) as result:
        assert result.format == "PNG"
        assert result.info["dpi"] == pytest.approx((300, 300), abs=0.1)
        assert result.size == (4500, 2300)


def test_morning_pack_renders_taxonomy_tokens_forensics_and_decomposition(tmp_path):
    import build_morning_pack
    assert "F4 — large VLMs" in {entry[0]: entry[1] for entry in build_morning_pack.TAXONOMY_MAPPING}
    rendered_taxonomy = "\n".join(build_morning_pack.taxonomy_markdown())
    assert "F6 Hybrid-Kaskade" in rendered_taxonomy
    tokens = {"totals": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120,
                         "cost_usd": 0.0},
              "runs": [{"name": "f4_gemini4h", "sheets": 1, "rows_with_usage": 0,
                        "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0,
                        "rows_with_nonzero_tokens": 0, "cost_usd": 0.0, "rows_with_nonzero_cost": 0}]}
    rendered = "\n".join(build_morning_pack.tokens_markdown(tokens))
    assert "0.000000" in rendered and "Prompt-Tokens **100**" in rendered
    forensics = {"run": {"name": "f6", "path": "f6.jsonl", "sheets": 1, "clipped_sheets": 1,
                         "clipped_sheets_committed": 1, "clipped_sheets_abstained": 0,
                         "by_cause": {"text_collision_at_fold": 1},
                         "by_cause_committed": {"text_collision_at_fold": 1},
                         "by_cause_abstained": {},
                         "sheet_details": [{"work_id": "w", "source_page": 2, "class": "2->1",
                                            "real_ink_clip": True, "abstained": False,
                                            "cause": "text_collision_at_fold",
                                            "axis_deltas": {"x": -0.1}}]}}
    rendered = "\n".join(build_morning_pack.forensics_markdown(forensics))
    assert "text_collision_at_fold" in rendered and "x-0.1000" in rendered
    decomposition = {"pairs": [{"name": "f0_vs_f6", "baseline": "f0.jsonl", "candidate": "f6.jsonl",
                                "paired_sheets": 105,
                                "abstention_only_clip_switches": {"count": 2},
                                "committed_clip_changes": {"worsened": [], "improved": [], "unchanged": 103},
                                "em_sheet": {"b": 0, "c": 2, "p_exact": 0.5, "lost_by_candidate": [
                                    {"work_id": "w", "source_page": 4, "class": "2->1",
                                     "candidate": {"mechanism": "gutter_misgrab", "clip_cause": None,
                                                   "axis_deltas": {"x": 0.05}}}]}}]}
    rendered = "\n".join(build_morning_pack.decomposition_markdown(decomposition))
    assert "b=**0**" in rendered and "c=**2**" in rendered and "gutter_misgrab" in rendered
    cropbox = {"results": [{"work_id": f"w{index}", "class": "1->1", "source_page": 1,
                            "content_sha256_equal": True, "image_sha256_equal": True,
                            "cropbox_changed": False, "writer_mutation_detected": False}
                           for index in range(25)],
               "summary": {"audited": 549, "cropbox_changed": 34, "rotate_changed": 0,
                           "content_identical": 549, "images_identical": 549, "mutations": 0}}
    rendered = "\n".join(build_morning_pack.cropbox_markdown(cropbox))
    assert "549" in rendered and "34" in rendered and "ersten 20 von 25 Bögen" in rendered


def test_margin_analysis_cli_uses_ruler_free_png_and_writes_reports(tmp_path):
    from PIL import Image, ImageDraw
    truth = {"work_id": "w", "source_page": 1, "class": "1->1", "quell_pdf_sha256": "unused-with-png",
             "targets": [{"target_page": 1, "box": [0, 0, 1, 1], "cut_rotation": 0, "rotation": 0}]}
    prediction = {"work_id": "w", "source_page": 1, "predictions": [
        {"target_page": 1, "box": [0.3, 0.25, 0.7, 0.75], "cut_rotation": 0, "rotation": 0}]}
    (tmp_path / "gt.jsonl").write_text(json.dumps(truth) + "\n", encoding="utf-8")
    (tmp_path / "pred.jsonl").write_text(json.dumps(prediction) + "\n", encoding="utf-8")
    image_dir = tmp_path / "images"
    image_dir.mkdir()
    image = Image.new("L", (200, 200), 255)
    ImageDraw.Draw(image).rectangle((70, 60, 129, 139), fill=0)
    image.save(image_dir / "w_p0001.png")
    assert analyze_margin_effect.main(["--ground-truth", str(tmp_path / "gt.jsonl"),
                                       "--corpus-dir", str(tmp_path), "--image-dir", str(image_dir),
                                       "--max-per-work", "1", "--predictions", f"tight={tmp_path / 'pred.jsonl'}",
                                       "--output-json", str(tmp_path / "analysis.json"),
                                       "--output-md", str(tmp_path / "analysis.md")]) == 0
    report = json.loads((tmp_path / "analysis.json").read_text(encoding="utf-8"))
    assert report["source_render"] == {"dpi": 150, "colorspace": "grayscale", "ruler_margin": False}
    assert report["runs"][0]["topology_em_sheet"] == 1.0
    assert report["runs"][0]["real_ink_clip_rate_targets"] == 0.0
    assert "Real ink clip" in (tmp_path / "analysis.md").read_text(encoding="utf-8")


def test_comparison_figure_is_a_300_dpi_png(tmp_path):
    fitz = pytest.importorskip("fitz")
    from PIL import Image
    ground_truth, f4_rows, f4b_rows = [], [], []
    for work_id, class_name, boxes in [
        ("one", "1->1", [[0, 0, 1, 1]]),
        ("two", "2->1", [[0, 0, 0.5, 1], [0.5, 0, 1, 1]]),
        ("four", "4->1", [[0, 0, 0.5, 0.5], [0.5, 0, 1, 0.5],
                            [0, 0.5, 0.5, 1], [0.5, 0.5, 1, 1]]),
    ]:
        document = fitz.open()
        page = document.new_page(width=200, height=300)
        page.insert_text((50, 100), work_id)
        document.save(tmp_path / f"{work_id}.pdf")
        document.close()
        targets = [{"target_page": index + 1, "box": box, "cut_rotation": 0, "rotation": 0}
                   for index, box in enumerate(boxes)]
        truth = {"work_id": work_id, "source_page": 1, "class": class_name,
                 "quell_pdf_sha256": hashlib.sha256((tmp_path / f"{work_id}.pdf").read_bytes()).hexdigest(),
                 "targets": targets}
        ground_truth.append(truth)
        for rows, variant in ((f4_rows, "vlm_ruler"), (f4b_rows, "vlm_ruler_partition")):
            rows.append({"work_id": work_id, "source_page": 1, "variant": variant,
                         "predictions": [dict(target) for target in targets]})
    for name, rows in (("gt", ground_truth), ("f4", f4_rows), ("f4b", f4b_rows)):
        (tmp_path / f"{name}.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    output = tmp_path / "comparison.png"
    assert render_comparison_figure.main(["--ground-truth", str(tmp_path / "gt.jsonl"),
                                          "--corpus-dir", str(tmp_path), "--f4-jsonl", str(tmp_path / "f4.jsonl"),
                                          "--f4b-jsonl", str(tmp_path / "f4b.jsonl"), "--output-png", str(output)]) == 0
    with Image.open(output) as result:
        assert result.format == "PNG"
        assert result.info["dpi"] == pytest.approx((300, 300), abs=0.1)
        assert result.width >= 3000


def test_f6_comparison_mode_uses_pinned_examples_and_adaptive_boxes(tmp_path):
    fitz = pytest.importorskip("fitz")
    from PIL import Image

    examples = [
        ("Meder_1982_DieResultatederUntersuchung", "1->1",
         [[0, 0, 1, 1]], [[0, 0, 1, 1]]),
        ("Meder_1986_TypologischeKlassifikation", "2->1",
         [[0, 0, 0.5, 1], [0.5, 0, 1, 1]], [[0, 0, 0.615, 1], [0.615, 0, 1, 1]]),
        ("Meder_1978_Gegenstandsbereich", "4->1",
         [[0, 0, 0.5, 0.5], [0.5, 0, 1, 0.5], [0, 0.5, 0.5, 1], [0.5, 0.5, 1, 1]],
         [[0, 0, 0.6, 0.4], [0.6, 0, 1, 0.4], [0, 0.4, 0.6, 1], [0.6, 0.4, 1, 1]]),
    ]
    ground_truth, f4b_rows, f6_rows = [], [], []
    for work_id, class_name, rigid_boxes, adaptive_boxes in examples:
        document = fitz.open()
        page = document.new_page(width=200, height=300)
        page.insert_text((50, 100), "example")
        document.save(tmp_path / f"{work_id}.pdf")
        document.close()
        ground_truth.append({
            "work_id": work_id, "source_page": 1, "class": class_name,
            "quell_pdf_sha256": hashlib.sha256((tmp_path / f"{work_id}.pdf").read_bytes()).hexdigest(),
            "targets": [{"target_page": index + 1, "box": box, "cut_rotation": 0, "rotation": 0}
                        for index, box in enumerate(rigid_boxes)],
        })
        for rows, boxes in ((f4b_rows, rigid_boxes), (f6_rows, adaptive_boxes)):
            rows.append({"work_id": work_id, "source_page": 1, "predictions": [
                {"target_page": index + 1, "box": box, "cut_rotation": 0, "rotation": 0}
                for index, box in enumerate(boxes)]})
    for name, rows in (("gt", ground_truth), ("f4b", f4b_rows), ("f6", f6_rows)):
        (tmp_path / f"{name}.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows),
                                                encoding="utf-8")
    selected = render_comparison_figure.select_f6_examples(ground_truth, f4b_rows, f6_rows)
    assert [example["truth"]["work_id"] for example in selected] == [item[0] for item in examples]
    output = tmp_path / "f6-examples.png"
    assert render_comparison_figure.main([
        "--mode", "f4b_vs_f6", "--ground-truth", str(tmp_path / "gt.jsonl"),
        "--corpus-dir", str(tmp_path), "--f4b-jsonl", str(tmp_path / "f4b.jsonl"),
        "--f6-jsonl", str(tmp_path / "f6.jsonl"), "--output-png", str(output)]) == 0
    with Image.open(output) as result:
        assert result.format == "PNG"
        assert result.info["dpi"] == pytest.approx((300, 300), abs=0.1)
        assert result.size == (4500, 2200)


def test_morning_pack_consolidates_metrics_on_exact_subset_intersection(tmp_path):
    fitz = pytest.importorskip("fitz")
    from PIL import Image

    document = fitz.open()
    for _ in range(3):
        document.new_page(width=100, height=100)
    document.save(tmp_path / "work.pdf")
    document.close()
    ground_truth = [
        {"work_id": "work", "source_page": page, "class": "1->1",
         "quell_pdf_sha256": hashlib.sha256((tmp_path / "work.pdf").read_bytes()).hexdigest(),
         "targets": [{"target_page": 1, "box": [0, 0, 1, 1], "cut_rotation": 0, "rotation": 0}]}
        for page in range(1, 4)
    ]

    def prediction(page, exact=True):
        return {"work_id": "work", "source_page": page, "latency_seconds": page / 10,
                "predictions": [{"target_page": 1, "box": [0, 0, 1, 1] if exact else [0, 0, 0.5, 1],
                                 "cut_rotation": 0, "rotation": 0}]}

    files = {}
    run_rows = {
        "full_f0": [prediction(page) for page in range(1, 4)],
        "full_f4": [prediction(page, page == 1) for page in range(1, 4)],
        "f0": [prediction(1), prediction(2)],
        "f1": [prediction(1, False), prediction(2, False)],
        "f4": [prediction(1), prediction(3)],
        "f4b": [prediction(1)],
    }
    for name, rows in run_rows.items():
        path = tmp_path / f"{name}.jsonl"
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        files[name] = path
    gt_path = tmp_path / "gt.jsonl"
    gt_path.write_text("".join(json.dumps(row) + "\n" for row in ground_truth), encoding="utf-8")
    cropbox_path = tmp_path / "cropbox_invariance.json"
    cropbox_path.write_text(json.dumps({
        "summary": {"audited": 1, "content_identical": 1, "images_identical": 1, "mutations": 0},
        "results": [{"work_id": "work", "class": "1->1", "source_page": 1,
                     "content_sha256_equal": True, "image_sha256_equal": True,
                     "cropbox_changed": True, "writer_mutation_detected": False}],
    }), encoding="utf-8")
    figure = tmp_path / "comparison.png"
    Image.new("RGB", (10, 10), "white").save(figure, dpi=(300, 300))
    output = tmp_path / "morning.md"

    assert build_morning_pack.main([
        "--ground-truth", str(gt_path), "--corpus-dir", str(tmp_path),
        "--cropbox-json", str(cropbox_path),
        "--full-runs", f"F0={files['full_f0']}", "--full-runs", f"F4={files['full_f4']}",
        "--subset-runs", f"F0={files['f0']}", "--subset-runs", f"F1={files['f1']}",
        "--subset-runs", f"F4={files['f4']}", "--subset-runs", f"F4b={files['f4b']}",
        "--figure-png", str(figure), "--output-md", str(output),
    ]) == 0

    markdown = output.read_text(encoding="utf-8")
    assert "## 1. Stream-Invarianz" in markdown
    assert "## 2. Voll-Holdout (549 Bögen)" in markdown
    assert "## 3. Exakte Schnittmenge (105-Bögen-Subset)" in markdown
    assert "N_intersection = **1**" in markdown
    assert "EM sheet work-bootstrap 95%" in markdown
    assert "Real ink clip targets" in markdown and "McNemar p exact" in markdown
    assert "![Vergleich der Verfahren](comparison.png)" in markdown
    assert "## 4. SHA-256-Prüfsummen" in markdown
    assert hashlib.sha256(gt_path.read_bytes()).hexdigest() in markdown
    assert hashlib.sha256(figure.read_bytes()).hexdigest() in markdown


def test_sheet_selectors_accept_work_page_and_prefer_printed_inner_sheets():
    parse = render_comparison_figure._requested_groups
    assert parse(["1->1=Meder_1982_DieResultatederUntersuchung:17"]) == {
        "1->1": ("Meder_1982_DieResultatederUntersuchung", 17)}
    assert parse(["2->1=work"]) == {"2->1": ("work", None)}
    assert parse(["4->1=a:2", "2->1=b:8"]) == {"4->1": ("a", 2), "2->1": ("b", 8)}
    assert parse(["one", "two", "four"]) == {"1->1": ("one", None), "2->1": ("two", None),
                                             "4->1": ("four", None)}
    for invalid in ("2->1=work:abc", "2->1=work:0", "9->9=work", "2->1=:3", "work"):
        with pytest.raises(ValueError):
            parse([invalid])

    def sheet(work_id, page, class_name, boxes):
        return {"work_id": work_id, "source_page": page, "class": class_name,
                "quell_pdf_sha256": "unused",
                "targets": [{"target_page": index + 1, "box": box, "cut_rotation": 0, "rotation": 0}
                            for index, box in enumerate(boxes)]}

    two_up = [[0, 0, 0.5, 1], [0.5, 0, 1, 1]]
    four_up = [[0, 0, 0.5, 0.5], [0.5, 0, 1, 0.5], [0, 0.5, 0.5, 1], [0.5, 0.5, 1, 1]]
    ground_truth = [sheet("inner", 1, "2->1", two_up), sheet("inner", 2, "2->1", two_up),
                    sheet("inner", 17, "2->1", two_up),
                    sheet("single", 1, "1->1", [[0, 0, 1, 1]]),
                    sheet("single", 5, "1->1", [[0, 0, 1, 1]]),
                    sheet("quad", 1, "4->1", four_up), sheet("quad", 2, "4->1", four_up)]
    f4_rows = [{"work_id": row["work_id"], "source_page": row["source_page"],
                "predictions": list(row["targets"])} for row in ground_truth]
    f4b_rows = [dict(row) for row in f4_rows]

    auto = render_comparison_figure.select_examples(ground_truth, f4_rows, f4b_rows)
    assert [(example["group"], example["truth"]["work_id"], example["truth"]["source_page"])
            for example in auto] == [("1->1", "single", 5), ("2->1", "inner", 2), ("4->1", "quad", 2)]

    pinned = render_comparison_figure.select_examples(
        ground_truth, f4_rows, f4b_rows, ["1->1=single:1", "2->1=inner:17", "4->1=quad:1"])
    assert [example["truth"]["source_page"] for example in pinned] == [1, 17, 1]

    with pytest.raises(ValueError):
        render_comparison_figure.select_examples(ground_truth, f4_rows, f4b_rows, ["2->1=inner:99"])

    assert render_comparison_figure.select_gutter_sheet(ground_truth)["truth"]["source_page"] == 2
    assert render_comparison_figure.select_gutter_sheet(
        ground_truth, ["2->1=inner:17"])["truth"]["source_page"] == 17
    with pytest.raises(ValueError):
        render_comparison_figure.select_gutter_sheet(ground_truth, ["1->1=single:5"])
    with pytest.raises(ValueError):
        render_comparison_figure.select_gutter_sheet([sheet("rot", 3, "2->1 (90°)", two_up)],
                                                     ["2->1=rot:3"])


def test_printed_sheet_preference_applies_only_to_the_automatic_fallback(tmp_path):
    fitz = pytest.importorskip("fitz")

    document = fitz.open()
    document.new_page(width=400, height=560)  # sheet 1 is not part of this check
    blank_slot = document.new_page(width=400, height=560)
    for line in range(40):
        blank_slot.insert_text((270, 60 + line * 12), f"rechte Seite {line:02d}", fontsize=8)
    printed = document.new_page(width=400, height=560)
    for line in range(40):
        printed.insert_text((30, 60 + line * 12), f"linke Seite {line:02d}", fontsize=8)
        printed.insert_text((270, 60 + line * 12), f"rechte Seite {line:02d}", fontsize=8)
    document.save(tmp_path / "work.pdf")
    document.close()
    sha = hashlib.sha256((tmp_path / "work.pdf").read_bytes()).hexdigest()
    boxes = [[0.0, 0.0, 0.5, 1.0], [0.5, 0.0, 1.0, 1.0]]
    rows = [{"work_id": "work", "source_page": page_number, "class": "2->1",
             "quell_pdf_sha256": sha,
             "targets": [{"target_page": index + 1, "box": box, "cut_rotation": 0, "rotation": 0}
                         for index, box in enumerate(boxes)]}
            for page_number in (2, 3)]

    assert render_comparison_figure.sheet_is_printed(rows[0], tmp_path) is False
    assert render_comparison_figure.sheet_is_printed(rows[1], tmp_path) is True

    is_printed = lambda row: render_comparison_figure.sheet_is_printed(row, tmp_path)  # noqa: E731
    assert render_comparison_figure.select_gutter_sheet(rows, None, is_printed)["truth"]["source_page"] == 3
    assert render_comparison_figure.select_gutter_sheet(
        rows, ["2->1=work:2"], is_printed)["truth"]["source_page"] == 2
    assert render_comparison_figure.select_gutter_sheet(rows)["truth"]["source_page"] == 2


def test_f6_gutter_profile_panel_is_a_300_dpi_png_aligned_to_the_sheet(tmp_path, capsys):
    fitz = pytest.importorskip("fitz")
    from PIL import Image

    document = fitz.open()
    for _page_number in (1, 2):
        page = document.new_page(width=400, height=560)
        for line in range(40):
            y = 60 + line * 12
            page.insert_text((30, y), f"linke Seite Fliesstext Zeile {line:02d}", fontsize=8)
            page.insert_text((270, y), f"rechte Seite Fliesstext {line:02d}", fontsize=8)
    document.save(tmp_path / "work.pdf")
    document.close()
    sha = hashlib.sha256((tmp_path / "work.pdf").read_bytes()).hexdigest()
    boxes = [[0.0, 0.0, 0.6, 1.0], [0.6, 0.0, 1.0, 1.0]]
    rows = [{"work_id": "work", "source_page": page_number, "class": "2->1",
             "quell_pdf_sha256": sha,
             "targets": [{"target_page": index + 1, "box": box, "cut_rotation": 0, "rotation": 0}
                         for index, box in enumerate(boxes)]}
            for page_number in (1, 2)]
    (tmp_path / "gt.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")

    output = tmp_path / "gutter.png"
    assert render_comparison_figure.main([
        "--mode", "f6_gutter_profile", "--ground-truth", str(tmp_path / "gt.jsonl"),
        "--corpus-dir", str(tmp_path), "--output-png", str(output)]) == 0
    assert "F6_GUTTER_PROFILE work page=2" in capsys.readouterr().out

    with Image.open(output) as result:
        assert result.format == "PNG"
        assert result.info["dpi"] == pytest.approx((300, 300), abs=0.1)
        assert result.width >= 1200 and result.height >= 1200

    pinned_output = tmp_path / "gutter-pinned.png"
    assert render_comparison_figure.main([
        "--mode", "f6_gutter_profile", "--ground-truth", str(tmp_path / "gt.jsonl"),
        "--corpus-dir", str(tmp_path), "--sheets", "2->1=work:1",
        "--output-png", str(pinned_output)]) == 0
    assert "F6_GUTTER_PROFILE work page=1" in capsys.readouterr().out
    assert pinned_output.is_file()

    with pytest.raises(SystemExit):
        render_comparison_figure.main([
            "--mode", "f6_gutter_profile", "--ground-truth", str(tmp_path / "gt.jsonl"),
            "--corpus-dir", str(tmp_path), "--works", "2->1=work:1", "--sheets", "2->1=work:2",
            "--output-png", str(tmp_path / "unused.png")])

    example = render_comparison_figure.select_gutter_sheet(rows, ["2->1=work:2"])
    canvas, metrics = render_comparison_figure.gutter_panel(example, tmp_path)
    scan_width, scan_height = metrics["source_size"]
    profile = render_comparison_figure.gutter_profile(
        render_comparison_figure._render_source_150(example["truth"], tmp_path), "x")

    assert profile["size"] == scan_width
    assert float(profile["positions"][0]) > 0.0 and float(profile["positions"][-1]) < 1.0
    assert metrics["search_window"] == (0.35, 0.65)
    assert 0.35 <= metrics["x_f6"] <= 0.65
    assert metrics["ground_truth_x"] == pytest.approx(0.6)
    assert canvas.width == max(scan_width + 180, 1500)
    assert canvas.height > scan_height

    pixels = np.asarray(canvas.convert("RGB"))
    margin = 90
    corridor = tuple(int(channel) for channel in
                     bytes.fromhex(render_comparison_figure.CORRIDOR_FILL.lstrip("#")))
    probe = margin + int(0.45 * scan_width)
    corridor_rows = [y for y in range(canvas.height)
                     if tuple(int(value) for value in pixels[y, probe]) == corridor]
    assert corridor_rows
    columns = [x for x in range(canvas.width)
               if tuple(int(value) for value in pixels[corridor_rows[0], x]) == corridor]
    assert min(columns) == pytest.approx(margin + 0.35 * scan_width, abs=4)
    assert max(columns) == pytest.approx(margin + 0.65 * scan_width, abs=4)
