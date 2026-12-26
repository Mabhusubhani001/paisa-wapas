"""Unit tests for per-category Prism evaluation metrics, calibration, and dataset."""

import json

from backend.eval.eval_prism import (
    DATASET_PATH,
    EvalPrediction,
    compute_binary_metrics,
    compute_calibration_buckets,
    summarize_by_category,
)

EXPECTED_CATEGORIES = {
    "upi_autopay",
    "fee_review",
    "bill_overcharge",
    "pharma_comparison",
    "pre_spend_pause",
}


def test_labelled_dataset_covers_all_categories_pos_neg_and_hinglish():
    data = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    categories = {item["category"] for item in data}
    assert categories == EXPECTED_CATEGORIES

    languages = {item["language"] for item in data}
    assert "hi-IN" in languages and "en-IN" in languages

    for cat in EXPECTED_CATEGORIES:
        cat_items = [item for item in data if item["category"] == cat]
        assert any(item["expected_actionable"] is True for item in cat_items)
        assert any(item["expected_actionable"] is False for item in cat_items)


def test_binary_metrics_and_calibration_buckets():
    preds = [
        EvalPrediction("1", "upi_autopay", True, "review_cancel_mandate", 0.95, True, "review_cancel_mandate"),
        EvalPrediction("2", "upi_autopay", True, "review_cancel_mandate", 0.72, True, "review_cancel_mandate"),
        EvalPrediction("3", "upi_autopay", False, "keep_or_ignore", 0.60, True, "review_cancel_mandate"),
        EvalPrediction("4", "upi_autopay", False, "keep_or_ignore", 0.15, False, "keep_or_ignore"),
    ]
    m = compute_binary_metrics(preds, threshold=0.50)
    assert m["tp"] == 2
    assert m["fp"] == 1
    assert m["tn"] == 1
    assert m["fn"] == 0
    assert m["precision"] == round(2 / 3, 4)
    assert m["recall"] == 1.0
    assert m["false_positive_rate"] == 0.5
    assert m["action_accuracy"] == 0.75

    buckets = compute_calibration_buckets(preds, mid_threshold=0.50, high_threshold=0.90)
    assert len(buckets) == 3
    assert buckets[0]["count"] == 1 and buckets[0]["empirical_positive_rate"] == 0.0
    assert buckets[1]["count"] == 2 and buckets[1]["empirical_positive_rate"] == 0.5
    assert buckets[2]["count"] == 1 and buckets[2]["empirical_positive_rate"] == 1.0

    summary = summarize_by_category(preds)
    assert "upi_autopay" in summary
