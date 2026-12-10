import json
import runpy
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from job import config, ollama_mapping
from job.reasoned_answers import ReasoningBatch


@pytest.fixture
def evaluate(monkeypatch, browser_settings, capsys):
    monkeypatch.setenv(
        "JOB_AGENT_BROWSER_EXECUTABLE", browser_settings.browser_executable
    )

    def run(*args):
        monkeypatch.setattr(sys, "argv", ["evaluate.py", *args])
        runpy.run_path("tools/evaluate.py", run_name="__main__")
        return {
            r["mode"]: r for r in map(json.loads, capsys.readouterr().out.splitlines())
        }

    return run


def test_verbose_joins_questions_to_observed_answers_without_changing_scores(evaluate):
    aggregate = evaluate()
    details = evaluate("--verbose")
    assert set(aggregate) == set(details) == {"semantic", "deterministic", "reasoning"}
    for mode, row in details.items():
        assert row.keys() - aggregate[mode].keys() == {"question_details", "batches"}
        assert {k: row[k] for k in aggregate[mode] if k != "latency_ms"} == {
            k: v for k, v in aggregate[mode].items() if k != "latency_ms"
        }
        assert len(row["question_details"]) == row["questions"]
    questions = {q["control_id"]: q for q in details["reasoning"]["question_details"]}
    direct = questions["first"]
    assert direct["model_proposals"] == [] and direct["schema_passed"] is None
    assert direct["deterministic_validation_passed"] and direct["correct"]
    abroad = questions["abroad"]
    assert abroad["question"] == "Are you currently based in Germany?"
    assert abroad["expected_answer"] == abroad["final_answer"] == "No"
    assert abroad["model_proposals"] == [
        {"operation": "residence", "evidence_keys": ["country"]}
    ]
    draft = questions["draft"]
    assert (
        draft["outcome"] == "review_only_draft"
        and draft["deterministic_validation_passed"]
    )
    assert draft["final_answer"] is None and draft["correct"]
    rejected = questions["unspecified"]
    assert (
        rejected["schema_passed"]
        and rejected["deterministic_validation_passed"] is False
    )
    assert (
        rejected["outcome"] == "deterministic_rejection"
        and "currency" in rejected["reason"]
    )


@pytest.mark.parametrize(
    "reply", ["decisions", "invalid_items", "malformed", "unknown_id", "timeout"]
)
def test_verbose_diagnoses_actual_batch_and_preserves_direct_path(
    monkeypatch, evaluate, reply
):
    async def invoke(_settings, _model, _system, schema, payload):
        if schema is not ReasoningBatch:
            return '{"mappings":[]}'
        fields = json.loads(payload)["fields"]

        def proposal(prefix, op, key):
            fid = next(f["id"] for f in fields if f["label"].startswith(prefix))
            return {"field_id": fid, "operation": op, "evidence_key": key}

        if reply == "malformed":
            return '{"secret":"unreported-private-value",'
        if reply == "timeout":
            raise TimeoutError("unreported-private-value")
        proposals = [
            proposal("When can", "abstain", "none"),
            proposal("Are you open", "contract", "country"),
        ]
        if reply == "invalid_items":
            proposals[0]["operation"] = "send_email"
            proposals[1]["evidence_key"] = "cv.path"
            proposals[1]["extra"] = "unreported-private-value"
        if reply == "unknown_id":
            proposals.append(
                {
                    "field_id": "stale",
                    "operation": "residence",
                    "evidence_key": "country",
                }
            )
        return json.dumps({"proposals": proposals})

    monkeypatch.setattr(ollama_mapping, "_invoke", invoke)
    row = evaluate("--live", "--verbose")["reasoning"]
    assert "unreported-private-value" not in json.dumps(row)
    by_id = {q["control_id"]: q for q in row["question_details"]}
    assert by_id["first"]["correct"]
    start, contract, abroad = (by_id[k] for k in ("available", "contract", "abroad"))
    assert start["final_answer"] is None and not start["correct"]
    assert start["deterministic_validation_passed"] is None
    if reply == "decisions":
        assert start["outcome"] == "model_abstention" and start["schema_passed"]
        assert (
            contract["outcome"] == "invalid_evidence"
            and contract["deterministic_validation_passed"] is False
        )
        assert abroad["outcome"] == "missing_proposal" and not abroad["model_proposals"]
    elif reply == "invalid_items":
        assert (
            start["outcome"] == "unsupported_operation"
            and start["schema_passed"] is False
        )
        assert start["model_proposals"][0]["operation"] == "send_email"
        assert (
            contract["outcome"] == "invalid_evidence"
            and contract["deterministic_validation_passed"] is None
        )
        assert contract["model_proposals"][0]["evidence_keys"] == ["cv.path"]
        assert (
            abroad["outcome"] == "schema_failure"
        )  # never accepted, not a missing proposal
    elif reply == "malformed":
        assert start["outcome"] == "schema_failure" and start["schema_passed"] is False
        assert row["batches"][0]["schema_issues"][0]["error"] == "json_invalid"
    elif reply == "unknown_id":
        assert start["outcome"] == "batch_rejected" and start["schema_passed"]
        assert "stale" in row["batches"][0]["unmatched_proposals"]
    else:
        assert start["outcome"] == "provider_failure" and start["schema_passed"] is None
        assert "timed out" in start["reason"]


def test_edited_example_never_prints_details(monkeypatch, capsys):
    public = config.load_profile(Path("examples/profile.example.yaml"))
    changed = replace(
        public,
        candidate=public.candidate.model_copy(update={"city": "private sentinel"}),
    )
    monkeypatch.setattr(config, "load_profile", lambda _path: changed)
    monkeypatch.setattr(sys, "argv", ["evaluate.py", "--verbose"])
    with pytest.raises(ValueError, match="unmodified synthetic") as exc:
        runpy.run_path("tools/evaluate.py", run_name="__main__")
    assert "private sentinel" not in str(exc.value)
    assert capsys.readouterr().out == ""
