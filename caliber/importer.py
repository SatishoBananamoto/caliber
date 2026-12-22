"""Import predictions from external formats into caliber.

Supports:
- CALIBRATE.md format
- CSV format (claim,confidence,domain,correct,notes)
"""

from __future__ import annotations

import csv
import re
import warnings
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from caliber.tracker import TrustTracker, _validate_confidence

# "1.0" and "0.0" are what spreadsheets write for 1 and 0 when a column has blanks.
_CSV_RESULTS = {
    **dict.fromkeys(("true", "yes", "y", "1", "1.0", "correct"), True),
    **dict.fromkeys(("false", "no", "n", "0", "0.0", "incorrect"), False),
}


def import_calibrate_md(
    path: Path | str,
    tracker: TrustTracker,
) -> int:
    """Import predictions from a CALIBRATE.md-format file.

    Entries already in the tracker with the same details are skipped, so a
    growing file can be imported again. An entry whose ID is already recorded
    with different details raises ValueError: outcomes are never overwritten.

    Returns the number of new predictions imported.
    """
    recorded = {p.id: p for p in tracker.predictions}
    text = Path(path).read_text()
    count = 0

    pattern = (
        r"### \[P-(\d+)\] (\d{4}-\d{2}-\d{2}) — (\w+)\s*\n+"
        r"(.*?)(?=\n### \[P-|\n---|\Z)"
    )
    for m in re.finditer(pattern, text, re.DOTALL):
        pid = f"P-{m.group(1)}"
        date_str = m.group(2)
        domain = m.group(3)
        body = m.group(4).strip()

        claim_match = re.search(r"\*\*Prediction:\*\* (.+?)(?:\n|$)", body)
        conf_match = re.search(r"\*\*Confidence:\*\* (\d+)%", body)
        result_match = re.search(
            r"\*\*Result:\*\* (correct|incorrect|_pending_)", body
        )
        notes_match = re.search(
            r"\*\*Notes:\*\* (.+?)(?:\n\n|\Z)", body, re.DOTALL
        )

        if not all([claim_match, conf_match, result_match]):
            continue

        result = result_match.group(1)
        if result == "_pending_":
            continue

        claim = claim_match.group(1).strip()
        confidence = int(conf_match.group(1)) / 100
        correct = result == "correct"

        existing = recorded.get(pid)
        if existing is not None:
            if (
                existing.claim, existing.confidence, existing.domain, existing.outcome
            ) == (claim, confidence, domain, correct):
                continue
            raise ValueError(
                f"{pid} is already recorded with different details; "
                "recorded predictions are not overwritten"
            )

        ts = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        tracker.add_completed(
            claim=claim,
            confidence=confidence,
            domain=domain,
            correct=correct,
            timestamp=ts,
            notes=notes_match.group(1).strip() if notes_match else None,
            prediction_id=pid,
        )
        count += 1

    return count


def import_csv(
    path: Path | str,
    tracker: TrustTracker,
) -> int:
    """Import predictions from CSV.

    Expected columns: claim,confidence,domain,correct[,notes]
    Confidence can be 0.50-0.99 or 50-99.
    Correct should be "true"/"false", "yes"/"no", "y"/"n", "1"/"0" or
    "correct"/"incorrect".

    Rows with an empty result are skipped, with a UserWarning naming them.
    Any other problem raises ValueError and imports nothing.

    Returns the number of predictions imported.
    """
    required = ("claim", "confidence", "domain", "correct")
    completed = []
    no_result = []
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames is None or any(
            column not in reader.fieldnames for column in required
        ):
            raise ValueError(
                "CSV must have columns: claim,confidence,domain,correct[,notes]"
            )
        for row_number, row in enumerate(reader, start=2):
            try:
                conf = float(row["confidence"])
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"CSV row {row_number}: confidence must be a number"
                ) from exc
            if conf >= 1.0:
                conf /= 100

            claim = (row.get("claim") or "").strip()
            domain = (row.get("domain") or "").strip()
            if not claim or not domain:
                raise ValueError(
                    f"CSV row {row_number}: claim and domain are required"
                )

            try:
                conf = _validate_confidence(conf)
            except ValueError as exc:
                raise ValueError(f"CSV row {row_number}: {exc}") from exc

            result = (row.get("correct") or "").strip()
            if not result:
                no_result.append(row_number)
                continue
            if result.lower() not in _CSV_RESULTS:
                raise ValueError(
                    f"CSV row {row_number}: correct must be true/false, yes/no, "
                    f"1/0 or correct/incorrect, got {result!r}"
                )

            completed.append(
                dict(
                    claim=claim,
                    confidence=conf,
                    domain=domain,
                    correct=_CSV_RESULTS[result.lower()],
                    notes=(row.get("notes") or "").strip() or None,
                )
            )

    # Save only after every row has been checked, so fixing a bad row and
    # importing again does not record the earlier rows twice.
    for prediction in completed:
        tracker.add_completed(**prediction)

    if no_result:
        rows = ", ".join(map(str, no_result[:10])) + (", ..." if no_result[10:] else "")
        warnings.warn(
            f"1 CSV row has no result and was not imported (row {rows})"
            if len(no_result) == 1
            else f"{len(no_result)} CSV rows have no result and were not imported "
            f"(rows {rows})",
            stacklevel=2,
        )
    return len(completed)
