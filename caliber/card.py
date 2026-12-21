"""Trust Card generation.

A Trust Card is a machine-readable record of an agent's calibration:
when it stated a confidence, how often was it actually right?
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from caliber.tracker import Prediction


# Confidence bucket boundaries. The 60-79% range is split into two
# buckets because that is where miscalibration often concentrates.
BUCKET_RANGES = [
    (0.50, 0.59, "50-59"),
    (0.60, 0.69, "60-69"),
    (0.70, 0.79, "70-79"),
    (0.80, 0.89, "80-89"),
    (0.90, 0.99, "90-99"),
]

# Minimum verified predictions in a bucket before a significance test
# (and therefore a danger/strength zone) may be assigned.
SIGNIFICANCE_MIN_N = 5

# Absolute calibration gap required, in addition to significance,
# before a bucket is labelled a danger or strength zone.
ZONE_GAP_THRESHOLD = 0.10


def bucket_label(confidence: float) -> Optional[str]:
    """Return the bucket for a confidence, or None outside 0.50-0.99.

    A bucket runs up to the start of the next one, so in-between values
    such as 0.595 stay in "50-59" instead of falling between buckets.
    """
    if not BUCKET_RANGES[0][0] <= confidence <= BUCKET_RANGES[-1][1]:
        return None
    for low, _high, label in reversed(BUCKET_RANGES):
        if confidence >= low:
            return label
    return None


def _norm_cdf(x: float) -> float:
    """Standard normal CDF using math.erfc (no scipy needed)."""
    return 0.5 * math.erfc(-x / math.sqrt(2))


@dataclass
class BucketStats:
    """Statistics for one confidence bucket."""

    label: str
    predictions: int
    correct: int
    mean_confidence: Optional[float] = None

    @property
    def accuracy(self) -> Optional[float]:
        if self.predictions == 0:
            return None
        return self.correct / self.predictions

    @property
    def expected_accuracy(self) -> Optional[float]:
        """Expected accuracy: mean stated confidence in the bucket.

        Falls back to the bucket midpoint only when no confidence data
        was provided (bare unit-test construction).
        """
        if self.mean_confidence is not None:
            return self.mean_confidence
        if not self.label or "-" not in self.label:
            return None
        low = int(self.label.split("-")[0]) / 100
        high = int(self.label.split("-")[1]) / 100
        return (low + high) / 2

    @property
    def calibration_gap(self) -> Optional[float]:
        """Difference between mean stated confidence and actual accuracy.

        Positive = overconfident (accuracy < confidence).
        Negative = underconfident (accuracy > confidence).
        """
        if self.accuracy is None or self.expected_accuracy is None:
            return None
        return self.expected_accuracy - self.accuracy

    @property
    def significant(self) -> Optional[bool]:
        """Is the calibration gap statistically significant (p < 0.05)?

        Uses a normal approximation to a binomial test against the mean
        stated confidence in the bucket. Returns None if there is
        insufficient data (< SIGNIFICANCE_MIN_N predictions).
        """
        if self.predictions < SIGNIFICANCE_MIN_N or self.accuracy is None:
            return None
        p0 = self.expected_accuracy
        if p0 is None:
            return None
        p_hat = self.accuracy
        n = self.predictions
        se = math.sqrt(p0 * (1 - p0) / n)
        if se == 0:
            return None
        z = (p_hat - p0) / se
        p_value = 2 * (1 - _norm_cdf(abs(z)))
        return p_value < 0.05

    def to_dict(self) -> dict:
        d = {"predictions": self.predictions, "correct": self.correct}
        if self.mean_confidence is not None:
            d["mean_confidence"] = round(self.mean_confidence, 3)
        if self.accuracy is not None:
            d["accuracy"] = round(self.accuracy, 3)
            d["calibration_gap"] = round(self.calibration_gap, 3)
            sig = self.significant
            if sig is not None:
                d["significant"] = sig
            if self.predictions < SIGNIFICANCE_MIN_N:
                d["insufficient_data"] = True
        return d


@dataclass
class DomainStats:
    """Statistics for one prediction domain."""

    domain: str
    predictions: int
    correct: int
    avg_confidence: float

    @property
    def accuracy(self) -> Optional[float]:
        if self.predictions == 0:
            return None
        return self.correct / self.predictions

    def to_dict(self) -> dict:
        d = {
            "predictions": self.predictions,
            "correct": self.correct,
            "avg_confidence": round(self.avg_confidence, 3),
        }
        if self.accuracy is not None:
            d["accuracy"] = round(self.accuracy, 3)
        return d


def _format_gap(gap: float) -> str:
    """Human-readable calibration gap, shared with the CLI summary wording."""
    if abs(gap) < 0.05:
        return "well-calibrated"
    direction = "overconfident" if gap > 0 else "underconfident"
    return f"{abs(gap):.1%} ({direction})"


@dataclass
class TrustCard:
    """A calibration record for an AI agent, generated from verified predictions.

    The card answers:
    - Overall: how accurate is this agent?
    - By confidence: when it says 80%, is it right 80% of the time?
    - By domain: where is it strong? Where is it weak?
    - Calibration: is it over- or under-confident?
    """

    agent_name: str
    generated: datetime
    version: str = "0.1"
    total_predictions: int = 0
    total_verified: int = 0
    overall_accuracy: Optional[float] = None
    mean_confidence: Optional[float] = None
    mean_calibration_gap: Optional[float] = None
    confidence_buckets: dict[str, BucketStats] = field(default_factory=dict)
    domains: dict[str, DomainStats] = field(default_factory=dict)
    danger_zones: list[str] = field(default_factory=list)
    strength_zones: list[str] = field(default_factory=list)

    @classmethod
    def from_predictions(
        cls, agent_name: str, predictions: list[Prediction]
    ) -> TrustCard:
        """Build a Trust Card from verified predictions."""
        verified = [p for p in predictions if p.outcome is not None]
        if not verified:
            return cls(
                agent_name=agent_name,
                generated=datetime.now(timezone.utc),
                total_predictions=len(predictions),
            )

        correct = sum(1 for p in verified if p.outcome)
        overall_accuracy = correct / len(verified)
        mean_confidence = sum(p.confidence for p in verified) / len(verified)

        buckets: dict[str, BucketStats] = {}
        for _low, _high, label in BUCKET_RANGES:
            in_bucket = [p for p in verified if bucket_label(p.confidence) == label]
            bucket_correct = sum(1 for p in in_bucket if p.outcome)
            mean_conf = (
                sum(p.confidence for p in in_bucket) / len(in_bucket)
                if in_bucket
                else None
            )
            buckets[label] = BucketStats(
                label=label,
                predictions=len(in_bucket),
                correct=bucket_correct,
                mean_confidence=mean_conf,
            )

        domain_groups: dict[str, list[Prediction]] = {}
        for p in verified:
            domain_groups.setdefault(p.domain, []).append(p)

        domains: dict[str, DomainStats] = {}
        for domain, preds in sorted(domain_groups.items()):
            d_correct = sum(1 for p in preds if p.outcome)
            d_avg_conf = sum(p.confidence for p in preds) / len(preds)
            domains[domain] = DomainStats(
                domain=domain,
                predictions=len(preds),
                correct=d_correct,
                avg_confidence=d_avg_conf,
            )

        # Zones require a significant miscalibration and enough data
        # for the significance test. Small samples are never labelled
        # as danger or strength zones.
        danger_zones = []
        strength_zones = []
        for label, bucket in buckets.items():
            if (
                bucket.predictions < SIGNIFICANCE_MIN_N
                or bucket.calibration_gap is None
                or bucket.significant is not True
            ):
                continue
            gap = bucket.calibration_gap
            if gap > ZONE_GAP_THRESHOLD:
                danger_zones.append(label)
            elif gap < -ZONE_GAP_THRESHOLD:
                strength_zones.append(label)

        # ECE-style: mean stated confidence minus overall accuracy.
        # Identical to the CLI summary gap, and to the n-weighted
        # average of per-bucket (mean_confidence - accuracy) gaps.
        mean_gap = mean_confidence - overall_accuracy

        return cls(
            agent_name=agent_name,
            generated=datetime.now(timezone.utc),
            total_predictions=len(predictions),
            total_verified=len(verified),
            overall_accuracy=overall_accuracy,
            mean_confidence=mean_confidence,
            mean_calibration_gap=mean_gap,
            confidence_buckets=buckets,
            domains=domains,
            danger_zones=danger_zones,
            strength_zones=strength_zones,
        )

    def to_dict(self) -> dict:
        """Serialize to the Trust Card JSON format."""
        d: dict = {
            "trust_version": self.version,
            "agent_name": self.agent_name,
            "generated": self.generated.isoformat(),
            "calibration": {
                "total_predictions": self.total_predictions,
                "total_verified": self.total_verified,
            },
        }

        cal = d["calibration"]
        if self.overall_accuracy is not None:
            cal["overall_accuracy"] = round(self.overall_accuracy, 3)
        if self.mean_confidence is not None:
            cal["mean_confidence"] = round(self.mean_confidence, 3)
        if self.mean_calibration_gap is not None:
            cal["mean_calibration_gap"] = round(self.mean_calibration_gap, 3)

        if self.confidence_buckets:
            cal["confidence_buckets"] = {
                label: bucket.to_dict()
                for label, bucket in self.confidence_buckets.items()
            }

        if self.domains:
            cal["domains"] = {
                name: stats.to_dict() for name, stats in self.domains.items()
            }

        if self.danger_zones:
            cal["danger_zones"] = self.danger_zones
        if self.strength_zones:
            cal["strength_zones"] = self.strength_zones

        return d

    def to_json(self, indent: int = 2) -> str:
        """Serialize to JSON string."""
        return json.dumps(self.to_dict(), indent=indent)

    def summary(self) -> str:
        """Human-readable summary of the Trust Card."""
        lines = [
            f"Trust Card: {self.agent_name}",
            f"Generated: {self.generated.strftime('%Y-%m-%d %H:%M UTC')}",
            f"Predictions: {self.total_verified} verified / {self.total_predictions} total",
        ]

        if self.overall_accuracy is not None:
            lines.append(
                f"Overall accuracy: {self.overall_accuracy:.1%}"
            )
        if self.mean_confidence is not None:
            lines.append(
                f"Mean confidence: {self.mean_confidence:.1%}"
            )
        if self.mean_calibration_gap is not None:
            lines.append(
                f"Calibration gap: {_format_gap(self.mean_calibration_gap)}"
            )

        if self.confidence_buckets:
            lines.append("\nConfidence buckets:")
            for label, bucket in self.confidence_buckets.items():
                if bucket.predictions > 0:
                    marker = ""
                    if label in self.danger_zones:
                        marker = " ⚠ DANGER"
                    elif label in self.strength_zones:
                        marker = " ✓ STRENGTH"
                    sig_note = ""
                    if bucket.predictions < SIGNIFICANCE_MIN_N:
                        sig_note = " [insufficient data]"
                    elif bucket.significant is False:
                        sig_note = " [not significant]"
                    lines.append(
                        f"  {label}%: {bucket.accuracy:.1%} accurate "
                        f"({bucket.predictions} predictions){marker}{sig_note}"
                    )

        if self.domains:
            lines.append("\nDomains:")
            for name, stats in self.domains.items():
                lines.append(
                    f"  {name}: {stats.accuracy:.1%} accurate "
                    f"({stats.predictions} predictions, "
                    f"avg confidence {stats.avg_confidence:.0%})"
                )

        if self.danger_zones:
            lines.append(
                f"\nDanger zones: {', '.join(f'{z}%' for z in self.danger_zones)}"
            )
        if self.strength_zones:
            lines.append(
                f"Strength zones: {', '.join(f'{z}%' for z in self.strength_zones)}"
            )

        return "\n".join(lines)
