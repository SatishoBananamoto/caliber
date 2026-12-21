"""Tests for caliber.card — Trust Card generation."""

import json
import pytest
from datetime import datetime, timezone

from caliber.tracker import TrustTracker, Prediction
from caliber.card import (
    TrustCard, BucketStats, DomainStats, BUCKET_RANGES, bucket_label,
)
from caliber.storage import MemoryStorage


class TestBucketStats:
    def test_accuracy(self):
        b = BucketStats(label="70-79", predictions=10, correct=7)
        assert b.accuracy == 0.7

    def test_accuracy_empty(self):
        b = BucketStats(label="70-79", predictions=0, correct=0)
        assert b.accuracy is None

    def test_expected_accuracy_uses_mean_confidence(self):
        b = BucketStats(label="70-79", predictions=2, correct=1, mean_confidence=0.72)
        assert b.expected_accuracy == 0.72

    def test_expected_accuracy_midpoint_fallback(self):
        b = BucketStats(label="70-79", predictions=1, correct=1)
        assert b.expected_accuracy == 0.745

    def test_calibration_gap_overconfident(self):
        # Mean confidence 75%, actual 50% → overconfident (positive gap)
        b = BucketStats(label="70-79", predictions=10, correct=5, mean_confidence=0.75)
        assert abs(b.calibration_gap - 0.25) < 1e-9

    def test_calibration_gap_underconfident(self):
        # Mean confidence 75%, actual 90% → underconfident (negative gap)
        b = BucketStats(label="70-79", predictions=10, correct=9, mean_confidence=0.75)
        assert abs(b.calibration_gap - (0.75 - 0.9)) < 1e-9

    def test_to_dict(self):
        b = BucketStats(label="80-89", predictions=5, correct=4, mean_confidence=0.84)
        d = b.to_dict()
        assert d["predictions"] == 5
        assert d["correct"] == 4
        assert d["accuracy"] == 0.8
        assert d["mean_confidence"] == 0.84
        assert abs(d["calibration_gap"] - 0.04) < 1e-9


class TestDomainStats:
    def test_accuracy(self):
        d = DomainStats(domain="codebase", predictions=6, correct=5, avg_confidence=0.73)
        assert abs(d.accuracy - 0.833) < 0.01

    def test_to_dict(self):
        d = DomainStats(domain="test", predictions=3, correct=2, avg_confidence=0.75)
        out = d.to_dict()
        assert out["predictions"] == 3
        assert out["avg_confidence"] == 0.75


class TestTrustCard:
    def _make_predictions(self, specs: list[tuple]) -> list[Prediction]:
        """Make predictions from (confidence, domain, correct) tuples."""
        preds = []
        for i, (conf, domain, correct) in enumerate(specs):
            preds.append(Prediction(
                id=f"P-{i+1:03d}",
                claim=f"prediction {i+1}",
                confidence=conf,
                domain=domain,
                timestamp=datetime(2026, 3, 24, tzinfo=timezone.utc),
                outcome=correct,
                verified_at=datetime(2026, 3, 24, 0, 1, tzinfo=timezone.utc),
            ))
        return preds

    def test_from_empty(self):
        card = TrustCard.from_predictions("empty-agent", [])
        assert card.total_verified == 0
        assert card.overall_accuracy is None
        assert card.danger_zones == []

    def test_basic_stats(self):
        preds = self._make_predictions([
            (0.80, "x", True),
            (0.80, "x", True),
            (0.80, "x", False),
        ])
        card = TrustCard.from_predictions("test", preds)
        assert card.total_verified == 3
        assert abs(card.overall_accuracy - 0.667) < 0.01
        assert abs(card.mean_confidence - 0.80) < 0.01

    def test_confidence_buckets(self):
        preds = self._make_predictions([
            (0.55, "a", True),   # 50-59
            (0.65, "a", False),  # 60-69
            (0.75, "a", True),   # 70-79
            (0.85, "a", True),   # 80-89
            (0.95, "a", True),   # 90-99
        ])
        card = TrustCard.from_predictions("test", preds)
        assert card.confidence_buckets["50-59"].predictions == 1
        assert card.confidence_buckets["60-69"].predictions == 1
        assert card.confidence_buckets["90-99"].accuracy == 1.0

    def test_domain_breakdown(self):
        preds = self._make_predictions([
            (0.80, "security", True),
            (0.80, "security", False),
            (0.80, "style", True),
        ])
        card = TrustCard.from_predictions("test", preds)
        assert "security" in card.domains
        assert "style" in card.domains
        assert card.domains["security"].predictions == 2
        assert card.domains["style"].accuracy == 1.0

    def test_danger_zone_detection(self):
        # Enough data, all wrong in 60-69% → significant overconfidence
        preds = self._make_predictions([
            (0.65, "a", False),
            (0.62, "a", False),
            (0.68, "a", False),
            (0.64, "a", False),
            (0.66, "a", False),
        ])
        card = TrustCard.from_predictions("test", preds)
        assert "60-69" in card.danger_zones

    def test_no_danger_zone_when_accurate(self):
        preds = self._make_predictions([
            (0.65, "a", True),
            (0.62, "a", True),
            (0.68, "a", True),
        ])
        card = TrustCard.from_predictions("test", preds)
        assert card.danger_zones == []

    def test_danger_zone_needs_min_sample(self):
        # Only 2 predictions — not enough to flag as danger zone
        preds = self._make_predictions([
            (0.65, "a", False),
            (0.62, "a", False),
        ])
        card = TrustCard.from_predictions("test", preds)
        assert "60-69" not in card.danger_zones

    def test_danger_zone_not_assigned_when_insufficient_data(self):
        # 3 predictions, all wrong — previously flagged, now gated
        preds = self._make_predictions([
            (0.65, "a", False),
            (0.62, "a", False),
            (0.68, "a", False),
        ])
        card = TrustCard.from_predictions("test", preds)
        bucket = card.confidence_buckets["60-69"]
        assert bucket.predictions == 3
        assert bucket.to_dict().get("insufficient_data") is True
        assert "60-69" not in card.danger_zones

    def test_to_json_roundtrip(self):
        preds = self._make_predictions([
            (0.80, "x", True),
            (0.65, "y", False),
        ])
        card = TrustCard.from_predictions("test", preds)
        j = card.to_json()
        data = json.loads(j)
        assert data["agent_name"] == "test"
        assert data["trust_version"] == "0.1"
        assert "calibration" in data

    def test_summary_output(self):
        preds = self._make_predictions([
            (0.80, "code", True),
            (0.70, "code", False),
            (0.90, "facts", True),
        ])
        card = TrustCard.from_predictions("test", preds)
        summary = card.summary()
        assert "test" in summary
        assert "Overall accuracy" in summary
        assert "code" in summary

    def test_perfect_calibration(self):
        """Agent that's right exactly as often as confidence implies."""
        preds = self._make_predictions([
            (0.80, "x", True),
            (0.80, "x", True),
            (0.80, "x", True),
            (0.80, "x", True),
            (0.80, "x", False),  # 4/5 = 80% accuracy at 80% confidence
        ])
        card = TrustCard.from_predictions("perfect", preds)
        bucket = card.confidence_buckets["80-89"]
        assert abs(bucket.calibration_gap) < 1e-9
        assert abs(card.mean_calibration_gap) < 1e-9

    def test_mean_gap_matches_mean_confidence_minus_accuracy(self):
        preds = self._make_predictions([
            (0.90, "api", True),
            (0.70, "api", True),
            (0.60, "arch", False),
        ])
        card = TrustCard.from_predictions("test", preds)
        expected = card.mean_confidence - card.overall_accuracy
        assert abs(card.mean_calibration_gap - expected) < 1e-12
        # 90% correct in the 90-99 bucket is not "underconfident by the midpoint"
        assert abs(card.confidence_buckets["90-99"].calibration_gap - (0.90 - 1.0)) < 1e-12

    def test_real_data_volume(self):
        """Generate a larger mixed record and check the card still builds."""
        import random
        random.seed(42)
        preds = []
        for i in range(36):
            conf = random.choice([0.55, 0.65, 0.70, 0.75, 0.80, 0.85, 0.90])
            correct = random.random() < conf  # probabilistically correct
            preds.append(Prediction(
                id=f"P-{i+1:03d}",
                claim=f"pred {i+1}",
                confidence=conf,
                domain=random.choice(["a", "b", "c"]),
                timestamp=datetime(2026, 3, 24, tzinfo=timezone.utc),
                outcome=correct,
                verified_at=datetime(2026, 3, 24, tzinfo=timezone.utc),
            ))
        card = TrustCard.from_predictions("volume-test", preds)
        assert card.total_verified == 36
        assert 0 < card.overall_accuracy < 1
        assert len(card.domains) <= 3


class TestBucketLabel:
    @pytest.mark.parametrize("confidence, label", [
        (0.50, "50-59"), (0.59, "50-59"), (0.595, "50-59"), (0.5999, "50-59"),
        (0.60, "60-69"), (0.695, "60-69"), (0.70, "70-79"), (0.795, "70-79"),
        (0.80, "80-89"), (0.895, "80-89"), (0.90, "90-99"), (0.99, "90-99"),
    ])
    def test_every_valid_confidence_has_a_bucket(self, confidence, label):
        assert bucket_label(confidence) == label

    def test_outside_the_valid_range(self):
        assert bucket_label(0.49) is None
        assert bucket_label(1.0) is None

    def test_whole_percentages_have_a_bucket(self):
        for percent in range(50, 100):
            low = int(bucket_label(percent / 100).split("-")[0])
            assert low <= percent <= low + 9

    def test_card_counts_in_between_confidences(self):
        """59.5% used to fall between 50-59 and 60-69 and vanish."""
        tracker = TrustTracker("between", storage=MemoryStorage())
        for i in range(20):
            tracker.add_completed(f"claim {i}", 0.595, "x", correct=False)
        card = tracker.generate_card()
        assert sum(b.predictions for b in card.confidence_buckets.values()) == 20
        assert card.danger_zones == ["50-59"]


class TestBucketSignificance:
    def test_insufficient_data(self):
        b = BucketStats(label="60-69", predictions=3, correct=1)
        assert b.significant is None  # too few for test

    def test_well_calibrated_not_significant(self):
        b = BucketStats(label="80-89", predictions=20, correct=17, mean_confidence=0.85)
        assert b.significant is False  # 85% at 85% expected — no gap

    def test_large_miscalibration_significant(self):
        b = BucketStats(label="60-69", predictions=100, correct=50, mean_confidence=0.65)
        assert b.significant is True  # 50% at 65% expected — real gap

    def test_significance_in_to_dict(self):
        b = BucketStats(label="70-79", predictions=10, correct=7)
        d = b.to_dict()
        assert "significant" in d
        assert isinstance(d["significant"], bool)

    def test_insufficient_in_to_dict(self):
        b = BucketStats(label="90-99", predictions=2, correct=2)
        d = b.to_dict()
        assert d.get("insufficient_data") is True


class TestStrengthZones:
    def _make_predictions(self, specs):
        preds = []
        for i, (conf, domain, correct) in enumerate(specs):
            preds.append(Prediction(
                id=f"P-{i+1:03d}", claim=f"pred {i+1}",
                confidence=conf, domain=domain,
                timestamp=datetime(2026, 3, 24, tzinfo=timezone.utc),
                outcome=correct,
                verified_at=datetime(2026, 3, 24, tzinfo=timezone.utc),
            ))
        return preds

    def test_strength_zone_detected(self):
        # Enough data, all correct in 50-59% → significant underconfidence
        preds = self._make_predictions([
            (0.55, "a", True),
            (0.52, "a", True),
            (0.58, "a", True),
            (0.54, "a", True),
            (0.56, "a", True),
        ])
        card = TrustCard.from_predictions("test", preds)
        assert "50-59" in card.strength_zones

    def test_no_strength_zone_when_calibrated(self):
        preds = self._make_predictions([
            (0.85, "a", True),
            (0.82, "a", False),
            (0.88, "a", True),
        ])
        card = TrustCard.from_predictions("test", preds)
        assert card.strength_zones == []

    def test_strength_zone_in_json(self):
        preds = self._make_predictions([
            (0.55, "a", True),
            (0.52, "a", True),
            (0.58, "a", True),
            (0.54, "a", True),
            (0.56, "a", True),
        ])
        card = TrustCard.from_predictions("test", preds)
        data = json.loads(card.to_json())
        assert "strength_zones" in data["calibration"]
        assert "50-59" in data["calibration"]["strength_zones"]

    def test_strength_zone_not_assigned_when_insufficient_data(self):
        preds = self._make_predictions([
            (0.55, "a", True),
            (0.52, "a", True),
            (0.58, "a", True),
        ])
        card = TrustCard.from_predictions("test", preds)
        assert card.confidence_buckets["50-59"].to_dict().get("insufficient_data") is True
        assert "50-59" not in card.strength_zones
        data = json.loads(card.to_json())
        assert "strength_zones" not in data["calibration"]
