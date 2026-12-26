"""Per-category precision, recall, FPR, and calibration evaluation for Sarvam Prism."""

import argparse
import asyncio
from collections import defaultdict
from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any

import httpx
from sarvamai import AsyncSarvamAI

from backend.config import get_settings
from backend.sarvam.adapters.prism_adapter import PRISM_MODEL_NAME, SarvamPrismAdapter
from backend.schemas.audit import (
    AuditFinding,
    DeterministicCalculation,
    RegulatoryReference,
)
from backend.schemas.common import Provenance

DATASET_PATH = Path(__file__).resolve().parent / "labelled_dataset.json"

_PRE_SPEND_QUESTIONS = {
    "should_pause": {
        "type": "noul",
        "instructions": (
            "Is this proposed purchase discretionary/impulse or budget-straining enough "
            "that the user should pause and reflect before spending, rather than an essential need "
            "comfortably within budget?"
        ),
        "criteria": {
            "true": "Discretionary, impulse, or budget-straining purchase worth pausing on",
            "false": "Essential medicine, groceries, utility, or low-impact spend comfortably within budget",
        },
    },
    "recommended_action": {
        "type": "choice",
        "instructions": "What guidance posture best fits this purchase?",
        "criteria": {
            "pause_and_reflect": "Suggest pausing, cooling off, or checking budget runway first",
            "proceed_essential": "Essential or low-impact spend; safe to proceed thoughtfully",
            "other": "Unclear or unrelated",
        },
    },
}


@dataclass(frozen=True)
class EvalPrediction:
    """Single evaluated dataset record."""

    item_id: str
    category: str
    expected_actionable: bool
    expected_action: str
    predicted_prob: float
    predicted_actionable: bool
    predicted_action: str


def compute_binary_metrics(
    records: list[EvalPrediction], *, threshold: float = 0.50
) -> dict[str, Any]:
    """Compute TP, FP, TN, FN, precision, recall, FPR, and action accuracy."""
    tp = fp = tn = fn = action_hits = 0
    for rec in records:
        pred_pos = rec.predicted_prob >= threshold
        if pred_pos and rec.expected_actionable:
            tp += 1
        elif pred_pos and not rec.expected_actionable:
            fp += 1
        elif not pred_pos and not rec.expected_actionable:
            tn += 1
        else:
            fn += 1

        if rec.predicted_action == rec.expected_action:
            action_hits += 1

    total = len(records)
    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    fpr = fp / (fp + tn) if (fp + tn) > 0 else 0.0
    action_acc = action_hits / total if total > 0 else 0.0

    return {
        "total": total,
        "tp": tp,
        "fp": fp,
        "tn": tn,
        "fn": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "false_positive_rate": round(fpr, 4),
        "action_accuracy": round(action_acc, 4),
    }


def compute_calibration_buckets(
    records: list[EvalPrediction],
    *,
    mid_threshold: float = 0.50,
    high_threshold: float = 0.90,
) -> list[dict[str, Any]]:
    """Bucket predictions by probability and compare mean predicted prob vs empirical positive rate."""
    buckets = [
        (f"[0.00, {mid_threshold:.2f})", 0.0, mid_threshold, False),
        (f"[{mid_threshold:.2f}, {high_threshold:.2f})", mid_threshold, high_threshold, False),
        (f"[{high_threshold:.2f}, 1.00]", high_threshold, 1.0, True),
    ]
    results: list[dict[str, Any]] = []
    for label, lo, hi, inclusive_hi in buckets:
        in_bucket = [
            r
            for r in records
            if (r.predicted_prob >= lo and (r.predicted_prob <= hi if inclusive_hi else r.predicted_prob < hi))
        ]
        count = len(in_bucket)
        if count == 0:
            results.append(
                {
                    "bucket": label,
                    "count": 0,
                    "mean_predicted_prob": None,
                    "empirical_positive_rate": None,
                }
            )
            continue
        mean_pred = sum(r.predicted_prob for r in in_bucket) / count
        empirical = sum(1 for r in in_bucket if r.expected_actionable) / count
        results.append(
            {
                "bucket": label,
                "count": count,
                "mean_predicted_prob": round(mean_pred, 4),
                "empirical_positive_rate": round(empirical, 4),
            }
        )
    return results


def _finding_from_item(item: dict[str, Any]) -> AuditFinding:
    f = item["finding"]
    return AuditFinding(
        finding_id=f["finding_id"],
        category=f["category"],
        title=f["title"],
        verification_status=f["verification_status"],
        observed_evidence=[
            Provenance(page_no=1, row_index=0, raw_text_redacted=f["title"])
        ],
        extraction_status=f["extraction_status"],
        deterministic_calc=DeterministicCalculation(
            rule_id=f["rule_id"],
            rule_version="eval_v1",
            inputs={},
            one_time_observed_paise=f.get("one_time_observed_paise"),
            recurring_cycle_paise=f.get("recurring_cycle_paise"),
            annualised_estimate_paise=f.get("annualised_estimate_paise"),
            explanation=f["explanation"],
        ),
        regulatory_basis=RegulatoryReference(
            source_key=None, verification_status="not_applicable"
        ),
        assumptions_and_limitations=f.get("assumptions", []),
    )


async def _eval_live_dataset(dataset: list[dict[str, Any]]) -> list[EvalPrediction]:
    settings = get_settings()
    if not settings.has_sarvam_api_key():
        raise RuntimeError("SARVAM_API_KEY is required in .env to run --live evaluation.")

    adapter = SarvamPrismAdapter(
        api_key=settings.sarvam_api_key,
        high_threshold=settings.prism_high_threshold,
        mid_threshold=settings.prism_mid_threshold,
    )
    predictions: list[EvalPrediction] = []

    async with httpx.AsyncClient(timeout=httpx.Timeout(25.0)) as http_client:
        client = AsyncSarvamAI(
            api_subscription_key=settings.sarvam_api_key,
            httpx_client=http_client,
        )
        for item in dataset:
            cat = item["category"]
            if cat == "pre_spend_pause":
                resp = await client.decisions.create(
                    model=PRISM_MODEL_NAME,
                    state=item["pre_spend_state"],
                    questions=_PRE_SPEND_QUESTIONS,  # type: ignore[arg-type]
                )
                prob = float(resp.answers["should_pause"].noul)  # type: ignore[union-attr]
                choice = str(resp.answers["recommended_action"].choice)  # type: ignore[union-attr]
                predictions.append(
                    EvalPrediction(
                        item_id=item["id"],
                        category=cat,
                        expected_actionable=bool(item["expected_actionable"]),
                        expected_action=item["expected_action"],
                        predicted_prob=round(prob, 6),
                        predicted_actionable=prob >= settings.prism_mid_threshold,
                        predicted_action=choice,
                    )
                )
            else:
                finding = _finding_from_item(item)
                triage, _usage = await adapter.triage_finding(finding)
                prob = triage.is_recoverable_prob if triage else 0.0
                action = triage.recommended_action if triage else "keep_or_ignore"
                predictions.append(
                    EvalPrediction(
                        item_id=item["id"],
                        category=cat,
                        expected_actionable=bool(item["expected_actionable"]),
                        expected_action=item["expected_action"],
                        predicted_prob=prob,
                        predicted_actionable=prob >= settings.prism_mid_threshold,
                        predicted_action=action,
                    )
                )
    return predictions


def summarize_by_category(
    predictions: list[EvalPrediction],
    *,
    mid_threshold: float = 0.50,
    high_threshold: float = 0.90,
) -> dict[str, Any]:
    """Compute per-category metrics and calibration buckets."""
    grouped: dict[str, list[EvalPrediction]] = defaultdict(list)
    for rec in predictions:
        grouped[rec.category].append(rec)

    report: dict[str, Any] = {}
    for cat in sorted(grouped.keys()):
        recs = grouped[cat]
        report[cat] = {
            "metrics": compute_binary_metrics(recs, threshold=mid_threshold),
            "calibration": compute_calibration_buckets(
                recs, mid_threshold=mid_threshold, high_threshold=high_threshold
            ),
        }
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate Sarvam Prism per-category calibration.")
    parser.add_argument("--live", action="store_true", help="Run live API evaluation against sarvam-prism.")
    args = parser.parse_args()

    dataset = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    if not args.live:
        counts: dict[str, int] = defaultdict(int)
        for item in dataset:
            counts[item["category"]] += 1
        print(json.dumps({"dataset_items": len(dataset), "counts_by_category": dict(counts)}, indent=2))
        return

    settings = get_settings()
    preds = asyncio.run(_eval_live_dataset(dataset))
    report = summarize_by_category(
        preds,
        mid_threshold=settings.prism_mid_threshold,
        high_threshold=settings.prism_high_threshold,
    )
    print(json.dumps({"dataset_items": len(preds), "by_category": report}, indent=2))


if __name__ == "__main__":
    main()
