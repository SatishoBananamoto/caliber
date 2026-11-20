"""Optional hash of a prediction's fields, plus a random salt.

This is a SHA-256 digest of claim, confidence, domain, timestamp, and salt.
If the hash is published *separately* before the outcome is known, a later
reveal can be checked against that published hash.

Storing the hash and the salt together in the local prediction log does not
prove that the prediction was made before the outcome was known, and it is
not a tamper-proof audit trail. Anyone with write access to the log can
recompute a new hash. There is no public timestamp or external witness.
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime


@dataclass
class Commitment:
    """A salted hash of prediction fields."""

    commitment_hash: str
    salt: str
    committed_at: datetime

    def to_dict(self) -> dict:
        return {
            "commitment_hash": self.commitment_hash,
            "salt": self.salt,
            "committed_at": self.committed_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict) -> Commitment:
        return cls(
            commitment_hash=data["commitment_hash"],
            salt=data["salt"],
            committed_at=datetime.fromisoformat(data["committed_at"]),
        )


def create_commitment(
    claim: str,
    confidence: float,
    domain: str,
    timestamp: datetime,
) -> Commitment:
    """Return a salted SHA-256 hash of the prediction fields.

    This does not, by itself, prove when the prediction was made.
    """
    salt = secrets.token_hex(16)
    data = _commitment_data(claim, confidence, domain, timestamp, salt)
    commitment_hash = hashlib.sha256(data.encode()).hexdigest()

    return Commitment(
        commitment_hash=commitment_hash,
        salt=salt,
        committed_at=timestamp,
    )


def verify_commitment(
    commitment: Commitment,
    claim: str,
    confidence: float,
    domain: str,
    timestamp: datetime,
) -> bool:
    """Return True if the revealed fields match the stored hash."""
    data = _commitment_data(claim, confidence, domain, timestamp, commitment.salt)
    expected_hash = hashlib.sha256(data.encode()).hexdigest()
    return expected_hash == commitment.commitment_hash


def _commitment_data(
    claim: str,
    confidence: float,
    domain: str,
    timestamp: datetime,
    salt: str,
) -> str:
    """Build the canonical string for hashing."""
    return f"{claim}|{confidence:.4f}|{domain}|{timestamp.isoformat()}|{salt}"
