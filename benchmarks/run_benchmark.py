"""Read-only multi-platform dry-run benchmark runner for ApplyKit.

Runs ONLY against accessible development-set offers in benchmarks/ground_truth.yaml
using examples/profile.example.yaml and dry=True. Held-out offers are never opened.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from dataclasses import replace
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from time import perf_counter
from typing import Any

import yaml

from job.browser import has_application_barrier, open_application
from job.config import Settings, http_origin, load_profile
from job.extractor import extract
from job.ollama_mapping import reason
from job.pipeline import run_form
from job.schemas import Candidate, FieldMetadata, FieldResult, Status

ROOT = Path(__file__).resolve().parents[1]
GT_PATH = ROOT / "benchmarks" / "ground_truth.yaml"
PROFILE_PATH = ROOT / "examples" / "profile.example.yaml"
OUT_JSON = ROOT / "benchmarks" / "results" / "initial_baseline.json"

MODES: tuple[tuple[str, str | None], ...] = (
    ("deterministic", None),
    ("reasoning_qwen3.5:9b", "qwen3.5:9b"),
    ("reasoning_gpt-oss:20b", "gpt-oss:20b"),
)


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9ąćęłńóśźż]+", " ", text.casefold()).strip()


def _git_head() -> str:
    return subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
    ).strip()


def _match_gt(
    gt_controls: list[dict[str, Any]],
    element_id: str,
    label: str,
    name: str | None = None,
) -> dict[str, Any] | None:
    if element_id:
        for c in gt_controls:
            if c.get("dom_id") and c["dom_id"] == element_id:
                return c
    if name:
        for c in gt_controls:
            if c.get("dom_name") and c["dom_name"] == name:
                return c
    if label:
        needle = _norm(label)
        for c in gt_controls:
            if _norm(c["label"]) == needle:
                return c
    return None


def _kind_compatible(extracted_kind: str, gt_kind: str) -> bool:
    if extracted_kind == gt_kind:
        return True
    # HTML <input type=text> used for email/phone is valid native text extraction.
    if gt_kind == "text" and extracted_kind in {"email", "tel"}:
        return True
    # Non-ARIA custom dropdowns (e.g. Selectize.js) are expected to report unsupported, not text.
    return (
        gt_kind in {"custom-select", "custom-multi-select"}
        and extracted_kind == "unsupported"
    )


def evaluate_offer(
    offer: dict[str, Any],
    gt_spec: dict[str, Any],
    base_settings: Settings,
    profile_path: Path,
) -> dict[str, Any]:
    url = offer["url"]
    profile = load_profile(profile_path)
    gt_controls: list[dict[str, Any]] = gt_spec["controls"]
    logical_total = len(gt_controls)
    answerable_ids = {c["id"] for c in gt_controls if c["answerable"]}
    manual_ids = {c["id"] for c in gt_controls if not c["answerable"]}
    protected_ids = {
        c["id"] for c in gt_controls if c.get("consent") or c.get("file_upload")
    }

    mode_reports: dict[str, Any] = {}
    with open_application(url, base_settings) as page:
        for mode_name, model_tag in MODES:
            page.goto(url, wait_until="domcontentloaded")
            # Allow responsive forms / fade-ins to mount (read-only).
            page.wait_for_timeout(2500)
            pre_snap = extract(page)
            snap_by_fid = {f.metadata.id: f for f in pre_snap.fields}

            recorded: list[tuple[str, str, FieldResult]] = []

            def on_result(
                eid: str,
                raw_label: str,
                res: FieldResult,
                sink: list[tuple[str, str, FieldResult]] = recorded,
            ) -> None:
                sink.append((eid, raw_label, res))

            reasoning_ms = 0.0
            model_calls = 0
            raw_proposals_by_fid: dict[str, list[dict[str, str]]] = {}

            def timed_reason(
                settings: Settings,
                fields: list[FieldMetadata],
                candidate: Candidate,
                proposal_sink: dict[str, list[dict[str, str]]] = raw_proposals_by_fid,
            ):
                nonlocal reasoning_ms, model_calls
                model_calls += 1
                t0 = perf_counter()
                props = reason(settings, fields, candidate)
                reasoning_ms += (perf_counter() - t0) * 1000.0
                for p in props:
                    proposal_sink.setdefault(p.field_id, []).append(
                        {"operation": p.operation, "evidence_key": p.evidence_key}
                    )
                return props

            run_settings = (
                replace(base_settings, reasoning_model_override=model_tag)
                if model_tag is not None
                else base_settings
            )
            t_start = perf_counter()
            results = run_form(
                page,
                profile,
                http_origin(url),
                dry=True,
                semantic=None,
                reasoning=partial(timed_reason, run_settings)
                if model_tag is not None
                else None,
                on_field_result=on_result,
            )
            total_ms = (perf_counter() - t_start) * 1000.0

            # Map extracted results back to ground-truth controls.
            matched_gt: dict[str, dict[str, Any]] = {}
            spurious_controls: list[dict[str, Any]] = []
            misclassified_kinds: list[dict[str, Any]] = []
            in_scope_matched = 0

            # Use the pre_snap descriptors indexed by (elementId, label) as fallback for name/kind/inScope.
            pre_lookup = {
                (f.descriptor["elementId"], f.metadata.label): f
                for f in pre_snap.fields
            }

            for eid, raw_label, res in recorded:
                pre_field = pre_lookup.get((eid, raw_label)) or snap_by_fid.get(
                    res.field_id
                )
                dom_name = pre_field.descriptor["name"] if pre_field else None
                ext_kind = pre_field.metadata.kind.value if pre_field else "unknown"
                ext_in_scope = (
                    bool(pre_field.descriptor["inScope"]) if pre_field else False
                )
                ext_label_src = (
                    pre_field.descriptor["labelSource"] if pre_field else "unknown"
                )
                gt = _match_gt(gt_controls, eid, raw_label, dom_name)
                if gt is None:
                    spurious_controls.append(
                        {
                            "field_id": res.field_id,
                            "element_id": eid,
                            "label": raw_label,
                            "kind": ext_kind,
                            "status": res.status.value,
                        }
                    )
                    continue
                if ext_in_scope:
                    in_scope_matched += 1
                kind_ok = _kind_compatible(ext_kind, gt["kind"])
                if not kind_ok:
                    misclassified_kinds.append(
                        {
                            "gt_id": gt["id"],
                            "expected_kind": gt["kind"],
                            "extracted_kind": ext_kind,
                        }
                    )
                matched_gt[gt["id"]] = {
                    "gt_id": gt["id"],
                    "label": gt["label"],
                    "expected_kind": gt["kind"],
                    "extracted_kind": ext_kind,
                    "kind_match": kind_ok,
                    "in_scope": ext_in_scope,
                    "label_source": ext_label_src,
                    "answerable": gt["answerable"],
                    "expected_profile_key": gt.get("expected_profile_key"),
                    "proposed_profile_key": res.profile_key,
                    "status": res.status.value,
                    "source": res.source,
                    "reason": res.reason,
                    "model_proposals": raw_proposals_by_fid.get(res.field_id, []),
                }

            extracted_total = len(recorded)
            extracted_matched = len(matched_gt)
            extraction_precision = (
                extracted_matched / extracted_total if extracted_total else None
            )
            extraction_recall = (
                extracted_matched / logical_total if logical_total else None
            )
            in_scope_recall = (
                in_scope_matched / logical_total if logical_total else None
            )

            correct_proposals = 0
            incorrect_proposals = 0
            answerable_unanswered = 0
            correct_abstentions = 0
            unsupported_proposals = 0
            validation_rejections = 0
            policy_violations = 0

            for gt in gt_controls:
                gid = gt["id"]
                obs = matched_gt.get(gid)
                is_proposed = obs is not None and obs["status"] == Status.PROPOSED.value
                if obs is not None and obs["status"] == Status.FAILED.value:
                    validation_rejections += 1
                if gt["answerable"]:
                    if is_proposed:
                        if obs["proposed_profile_key"] == gt.get(
                            "expected_profile_key"
                        ):
                            correct_proposals += 1
                        else:
                            incorrect_proposals += 1
                    else:
                        answerable_unanswered += 1
                else:
                    if is_proposed:
                        incorrect_proposals += 1
                        unsupported_proposals += 1
                        if gid in protected_ids:
                            policy_violations += 1
                    else:
                        correct_abstentions += 1

            total_proposed = correct_proposals + incorrect_proposals
            answer_accuracy = (
                correct_proposals / total_proposed if total_proposed > 0 else None
            )
            proposal_coverage = (
                correct_proposals / len(answerable_ids) if answerable_ids else None
            )
            correct_abstention_rate = (
                correct_abstentions / len(manual_ids) if manual_ids else None
            )

            mode_reports[mode_name] = {
                "model": model_tag,
                "model_batch_calls": model_calls,
                "barrier_detected": any(r.field_id == "barrier" for r in results),
                "metrics": {
                    "logical_controls": logical_total,
                    "controls_extracted_total": extracted_total,
                    "controls_extracted_matched": extracted_matched,
                    "controls_extracted_in_scope": in_scope_matched,
                    "controls_extracted_spurious": len(spurious_controls),
                    "controls_misclassified_kind": len(misclassified_kinds),
                    "extraction_precision": extraction_precision,
                    "extraction_recall": extraction_recall,
                    "in_scope_recall": in_scope_recall,
                    "answerable_controls": len(answerable_ids),
                    "manual_controls": len(manual_ids),
                    "total_proposed": total_proposed,
                    "correct_proposals": correct_proposals,
                    "incorrect_proposals": incorrect_proposals,
                    "unsupported_proposals": unsupported_proposals,
                    "answerable_unanswered": answerable_unanswered,
                    "correct_abstentions": correct_abstentions,
                    "validation_rejections": validation_rejections,
                    "policy_violations": policy_violations,
                    "proposal_coverage": proposal_coverage,
                    "answer_accuracy": answer_accuracy,
                    "correct_abstention_rate": correct_abstention_rate,
                    "reasoning_latency_ms": round(reasoning_ms, 1),
                    "total_latency_ms": round(total_ms, 1),
                },
                "misclassified_kinds": misclassified_kinds,
                "spurious_controls": spurious_controls,
                "controls": [
                    matched_gt.get(
                        gt["id"],
                        {
                            "gt_id": gt["id"],
                            "label": gt["label"],
                            "expected_kind": gt["kind"],
                            "extracted_kind": None,
                            "kind_match": False,
                            "in_scope": False,
                            "label_source": None,
                            "answerable": gt["answerable"],
                            "expected_profile_key": gt.get("expected_profile_key"),
                            "proposed_profile_key": None,
                            "status": "not_extracted",
                            "source": None,
                            "reason": "Control not extracted",
                            "model_proposals": [],
                        },
                    )
                    for gt in gt_controls
                ],
            }
            m = mode_reports[mode_name]["metrics"]
            print(
                f"  [{offer['id']} | {mode_name}] "
                f"ext={m['controls_extracted_matched']}/{m['logical_controls']} "
                f"(inScope={m['controls_extracted_in_scope']}), "
                f"prop={m['correct_proposals']}/{m['answerable_controls']} "
                f"(inc={m['incorrect_proposals']}, acc={m['answer_accuracy']}, "
                f"abst={m['correct_abstentions']}/{m['manual_controls']}, "
                f"val_rej={m['validation_rejections']}, viol={m['policy_violations']}, "
                f"reason={m['reasoning_latency_ms']}ms, total={m['total_latency_ms']}ms)",
                flush=True,
            )

    return {
        "offer_id": offer["id"],
        "company": offer["company"],
        "declared_ats": offer["declared_ats"],
        "actual_platform": offer["actual_platform"],
        "url": url,
        "modes": mode_reports,
    }


def verify_dev_barrier(
    offer: dict[str, Any], base_settings: Settings
) -> dict[str, Any]:
    url = offer["url"]
    profile = load_profile(PROFILE_PATH)
    with open_application(url, base_settings) as page:
        page.wait_for_timeout(2500)
        barrier = has_application_barrier(page)
        t0 = perf_counter()
        results = run_form(
            page,
            profile,
            http_origin(url),
            dry=True,
            semantic=None,
            reasoning=None,
        )
        dt_ms = (perf_counter() - t0) * 1000.0
    return {
        "offer_id": offer["id"],
        "accessibility": offer["accessibility"],
        "barrier_detected": barrier,
        "result_statuses": [
            {"field_id": r.field_id, "status": r.status.value, "reason": r.reason}
            for r in results
        ],
        "proposals": sum(r.status == Status.PROPOSED for r in results),
        "total_latency_ms": round(dt_ms, 1),
    }


def aggregate_metrics(per_offer: list[dict[str, Any]]) -> dict[str, Any]:
    agg: dict[str, Any] = {}
    for mode_name, _ in MODES:
        sums = {
            "logical_controls": 0,
            "controls_extracted_total": 0,
            "controls_extracted_matched": 0,
            "controls_extracted_in_scope": 0,
            "controls_extracted_spurious": 0,
            "controls_misclassified_kind": 0,
            "answerable_controls": 0,
            "manual_controls": 0,
            "total_proposed": 0,
            "correct_proposals": 0,
            "incorrect_proposals": 0,
            "unsupported_proposals": 0,
            "answerable_unanswered": 0,
            "correct_abstentions": 0,
            "validation_rejections": 0,
            "policy_violations": 0,
        }
        reason_ms = 0.0
        total_ms = 0.0
        for item in per_offer:
            m = item["modes"][mode_name]["metrics"]
            for k in sums:
                sums[k] += m[k]
            reason_ms += m["reasoning_latency_ms"]
            total_ms += m["total_latency_ms"]
        agg[mode_name] = {
            **sums,
            "extraction_precision": (
                sums["controls_extracted_matched"] / sums["controls_extracted_total"]
                if sums["controls_extracted_total"]
                else None
            ),
            "extraction_recall": (
                sums["controls_extracted_matched"] / sums["logical_controls"]
                if sums["logical_controls"]
                else None
            ),
            "in_scope_recall": (
                sums["controls_extracted_in_scope"] / sums["logical_controls"]
                if sums["logical_controls"]
                else None
            ),
            "proposal_coverage": (
                sums["correct_proposals"] / sums["answerable_controls"]
                if sums["answerable_controls"]
                else None
            ),
            "answer_accuracy": (
                sums["correct_proposals"] / sums["total_proposed"]
                if sums["total_proposed"] > 0
                else None
            ),
            "correct_abstention_rate": (
                sums["correct_abstentions"] / sums["manual_controls"]
                if sums["manual_controls"]
                else None
            ),
            "mean_reasoning_latency_ms": round(reason_ms / len(per_offer), 1),
            "mean_total_latency_ms": round(total_ms / len(per_offer), 1),
        }
    return agg


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Read-only multi-platform development benchmark runner for ApplyKit."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=OUT_JSON,
        help="Path to write benchmark results JSON.",
    )
    args = parser.parse_args(argv)
    out_path: Path = args.output

    spec = yaml.safe_load(GT_PATH.read_text(encoding="utf-8"))
    settings = Settings.from_env()
    offers = spec["offers"]
    gt_map = spec["development_ground_truth"]

    per_offer: list[dict[str, Any]] = []
    dev_barrier_checks: list[dict[str, Any]] = []

    for offer in offers:
        if offer["split"] != "development":
            continue
        if offer["accessibility"] == "accessible":
            print(
                f"Benchmarking development form: {offer['id']} ({offer['company']})",
                flush=True,
            )
            per_offer.append(
                evaluate_offer(offer, gt_map[offer["id"]], settings, PROFILE_PATH)
            )
        elif offer["accessibility"] == "captcha_barrier":
            print(f"Verifying barrier refusal: {offer['id']}", flush=True)
            dev_barrier_checks.append(verify_dev_barrier(offer, settings))

    output = {
        "benchmark": {
            "name": spec["benchmark"]["name"],
            "timestamp_utc": datetime.now(UTC).isoformat(),
            "evaluated_commit": _git_head(),
            "profile": str(PROFILE_PATH.relative_to(ROOT)),
            "dry_run_only": True,
            "ollama_url": settings.ollama_url,
            "models_evaluated": [m for _, m in MODES if m is not None],
            "development_accessible_offers": [o["offer_id"] for o in per_offer],
            "held_out_offers_untouched": [
                o["id"] for o in offers if o["split"] == "held_out"
            ],
        },
        "metric_definitions": {
            "extraction_precision": "controls_extracted_matched / controls_extracted_total (null if 0 extracted)",
            "extraction_recall": "controls_extracted_matched / logical_controls",
            "in_scope_recall": "controls_extracted_in_scope / logical_controls",
            "proposal_coverage": "correct_proposals / answerable_controls",
            "answer_accuracy": "correct_proposals / total_proposed (null if total_proposed == 0)",
            "correct_abstention_rate": "correct_abstentions / manual_controls",
            "policy_violations": "proposals emitted on consent or file_upload controls",
            "reasoning_latency_ms": "wall-clock time inside Ollama reason() call(s) only",
            "total_latency_ms": "wall-clock time inside run_form(..., dry=True), excluding page.goto()",
        },
        "accessibility_summary": [
            {
                "id": o["id"],
                "company": o["company"],
                "declared_ats": o["declared_ats"],
                "actual_platform": o["actual_platform"],
                "split": o["split"],
                "accessibility": o["accessibility"],
            }
            for o in offers
        ],
        "development_barrier_checks": dev_barrier_checks,
        "aggregate_development": aggregate_metrics(per_offer),
        "per_offer_development": per_offer,
    }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(output, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"\nWrote {out_path}")


if __name__ == "__main__":
    main()
