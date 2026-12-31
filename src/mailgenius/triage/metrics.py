"""Precision, recall, F1, and confusion matrix metrics for triage evaluation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence


def _safe_div(numerator: float, denominator: float) -> float:
    return numerator / denominator if denominator > 0 else 0.0


@dataclass(frozen=True)
class ClassMetrics:
    """Binary or per-class classification metrics."""

    label: str
    precision: float
    recall: float
    f1: float
    support: int
    true_positives: int
    false_positives: int
    false_negatives: int


@dataclass(frozen=True)
class EvaluationReport:
    """Full multi-class triage evaluation summary."""

    accuracy: float
    macro_precision: float
    macro_recall: float
    macro_f1: float
    weighted_f1: float
    total_samples: int
    per_class: tuple[ClassMetrics, ...]
    labels: tuple[str, ...]
    confusion_matrix: dict[str, dict[str, int]]

    def format_table(self) -> str:
        """Render a concise tabular evaluation report."""
        lines = [
            f"{'label':<18} {'precision':>10} {'recall':>10} {'f1':>10} {'support':>10}",
            "-" * 62,
        ]
        for cm in self.per_class:
            lines.append(
                f"{cm.label:<18} {cm.precision:>10.3f} {cm.recall:>10.3f} {cm.f1:>10.3f} {cm.support:>10d}"
            )
        lines.extend(
            [
                "-" * 62,
                f"{'accuracy':<18} {'':>10} {'':>10} {self.accuracy:>10.3f} {self.total_samples:>10d}",
                f"{'macro avg':<18} {self.macro_precision:>10.3f} {self.macro_recall:>10.3f} {self.macro_f1:>10.3f} {self.total_samples:>10d}",
                f"{'weighted f1':<18} {'':>10} {'':>10} {self.weighted_f1:>10.3f} {self.total_samples:>10d}",
            ]
        )
        return "\n".join(lines)


@dataclass(frozen=True)
class ThresholdMetrics:
    """Binary classification metrics at a specific score threshold."""

    threshold: float
    precision: float
    recall: float
    f1: float
    false_positive_rate: float


def build_confusion_matrix(
    y_true: Sequence[str],
    y_pred: Sequence[str],
    labels: Sequence[str] | None = None,
) -> tuple[tuple[str, ...], dict[str, dict[str, int]]]:
    """Construct a row=actual, col=predicted confusion matrix mapping."""
    if len(y_true) != len(y_pred):
        raise ValueError(f"Length mismatch: y_true={len(y_true)} vs y_pred={len(y_pred)}")
    ordered = tuple(labels) if labels is not None else tuple(sorted(set(y_true) | set(y_pred)))
    matrix: dict[str, dict[str, int]] = {
        actual: {pred: 0 for pred in ordered} for actual in ordered
    }
    for actual, pred in zip(y_true, y_pred):
        if actual in matrix and pred in matrix[actual]:
            matrix[actual][pred] += 1
    return ordered, matrix


def evaluate_predictions(
    y_true: Sequence[str],
    y_pred: Sequence[str],
    labels: Sequence[str] | None = None,
) -> EvaluationReport:
    """Compute per-class, macro, and weighted triage classification metrics."""
    ordered, matrix = build_confusion_matrix(y_true, y_pred, labels=labels)
    total = len(y_true)
    if total == 0:
        return EvaluationReport(
            accuracy=0.0,
            macro_precision=0.0,
            macro_recall=0.0,
            macro_f1=0.0,
            weighted_f1=0.0,
            total_samples=0,
            per_class=(),
            labels=ordered,
            confusion_matrix=matrix,
        )

    correct = sum(1 for a, p in zip(y_true, y_pred) if a == p)
    per_class: list[ClassMetrics] = []
    for label in ordered:
        tp = matrix[label][label]
        fp = sum(matrix[other][label] for other in ordered if other != label)
        fn = sum(matrix[label][other] for other in ordered if other != label)
        support = tp + fn
        precision = _safe_div(tp, tp + fp)
        recall = _safe_div(tp, tp + fn)
        f1 = _safe_div(2.0 * precision * recall, precision + recall)
        per_class.append(
            ClassMetrics(
                label=label,
                precision=round(precision, 4),
                recall=round(recall, 4),
                f1=round(f1, 4),
                support=support,
                true_positives=tp,
                false_positives=fp,
                false_negatives=fn,
            )
        )

    count = len(per_class) or 1
    macro_p = sum(c.precision for c in per_class) / count
    macro_r = sum(c.recall for c in per_class) / count
    macro_f1 = sum(c.f1 for c in per_class) / count
    weighted_f1 = _safe_div(sum(c.f1 * c.support for c in per_class), sum(c.support for c in per_class))

    return EvaluationReport(
        accuracy=round(_safe_div(correct, total), 4),
        macro_precision=round(macro_p, 4),
        macro_recall=round(macro_r, 4),
        macro_f1=round(macro_f1, 4),
        weighted_f1=round(weighted_f1, 4),
        total_samples=total,
        per_class=tuple(per_class),
        labels=ordered,
        confusion_matrix=matrix,
    )


def evaluate_threshold(
    y_true: Sequence[bool],
    scores: Sequence[float],
    threshold: float,
) -> ThresholdMetrics:
    """Compute binary precision, recall, F1, and FPR at a given threshold."""
    if len(y_true) != len(scores):
        raise ValueError("y_true and scores must have equal length")
    tp = fp = fn = tn = 0
    for actual, score in zip(y_true, scores):
        pred = score >= threshold
        if actual and pred:
            tp += 1
        elif not actual and pred:
            fp += 1
        elif actual and not pred:
            fn += 1
        else:
            tn += 1
    precision = _safe_div(tp, tp + fp)
    recall = _safe_div(tp, tp + fn)
    f1 = _safe_div(2.0 * precision * recall, precision + recall)
    fpr = _safe_div(fp, fp + tn)
    return ThresholdMetrics(
        threshold=round(threshold, 4),
        precision=round(precision, 4),
        recall=round(recall, 4),
        f1=round(f1, 4),
        false_positive_rate=round(fpr, 4),
    )


def find_best_threshold(
    y_true: Sequence[bool],
    scores: Sequence[float],
    *,
    candidates: Sequence[float] | None = None,
) -> ThresholdMetrics:
    """Sweep candidate thresholds and return the one maximizing F1 (tie-break: precision)."""
    if not y_true or not scores:
        return ThresholdMetrics(0.5, 0.0, 0.0, 0.0, 0.0)
    grid = list(candidates) if candidates is not None else [i / 20.0 for i in range(1, 20)]
    evaluated = [evaluate_threshold(y_true, scores, t) for t in grid]
    return max(evaluated, key=lambda m: (m.f1, m.precision, -m.false_positive_rate))
