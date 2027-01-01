"""Source-bound checks and ordered manifests for synthetic evidence only."""

import hashlib
import json
from dataclasses import asdict, dataclass, field

from careos.modules.billing.synthetic_batch import (
    MAX_REPORT_BYTES,
    BatchReport,
    _canonical,
    _digest,
    build_batch_report,
    verify_batch_report_json,
)
from careos.modules.billing.synthetic_reconciliation import MAX_ROWS, Allocation, Charge, Deposit

MAX_REVISIONS = 12
MAX_HISTORY_ROWS = 20_000
MAX_HISTORY_BYTES = 32 * 1024 * 1024
MAX_MANIFEST_BYTES = 64 * 1024


def _is_sha256(value: object) -> bool:
    if type(value) is not str:
        return False
    return len(value) == 64 and all(char in "0123456789abcdef" for char in value)


def verify_against_source(
    report_json: str,
    *,
    fixture_reference: str,
    charges: tuple[Charge, ...],
    deposits: tuple[Deposit, ...],
    allocations: tuple[Allocation, ...],
    expected_sha256: str,
) -> bool:
    """Check exact report bytes against separately supplied synthetic inputs.

    The expected digest must be retained independently. Neither the supplied
    source nor the digest is authenticated by this function.
    """
    if (
        type(report_json) is not str
        or len(report_json) > MAX_REPORT_BYTES
        or not _is_sha256(expected_sha256)
    ):
        return False
    try:
        if hashlib.sha256(report_json.encode("ascii")).hexdigest() != expected_sha256:
            return False
        rebuilt = build_batch_report(fixture_reference, charges, deposits, allocations)
        return rebuilt.to_json() == report_json
    except (TypeError, ValueError, RuntimeError, RecursionError):
        return False


@dataclass(frozen=True, slots=True)
class RevisionEntry:
    sequence: int
    previous_entry_sha256: str | None
    report_sha256: str
    input_sha256: str
    input_rows: int
    has_findings: bool
    same_input_as_previous: bool

    @property
    def entry_sha256(self) -> str:
        return _digest(asdict(self))


@dataclass(frozen=True, slots=True)
class RevisionManifest:
    fixture_reference: str
    entries: tuple[RevisionEntry, ...]
    schema_version: str = field(default="careos.synthetic-revision-manifest.v1", init=False)
    synthetic_only: bool = field(default=True, init=False)
    payment_authorized: bool = field(default=False, init=False)
    payer_rules_validated: bool = field(default=False, init=False)

    def to_json(self) -> str:
        return _canonical(asdict(self)).decode("ascii")

    @property
    def manifest_sha256(self) -> str:
        return hashlib.sha256(self.to_json().encode("ascii")).hexdigest()


def build_revision_manifest(reports: tuple[BatchReport, ...]) -> RevisionManifest:
    """Bind an ordered, bounded collection of already reconstructed reports.

    Repeated input is recorded explicitly, not silently collapsed. Restoring a
    previous input is permitted. There is no claim of real-world chronology.
    """
    if (
        type(reports) is not tuple
        or not 1 <= len(reports) <= MAX_REVISIONS
        or any(type(report) is not BatchReport for report in reports)
    ):
        raise ValueError("Provide a bounded tuple of synthetic reports")
    raw_reports: list[str] = []
    rows = 0
    size = 0
    for report in reports:
        # Check declared bounds before serialising objects. Reconstruction below
        # verifies that the actual counts match the declaration.
        if (
            type(report.counts.input_rows) is not int
            or not 1 <= report.counts.input_rows <= MAX_ROWS
            or type(report.rows) is not tuple
            or not 1 <= len(report.rows) <= MAX_ROWS
        ):
            raise ValueError("Invalid synthetic revision row counts")
        rows += report.counts.input_rows
        if rows > MAX_HISTORY_ROWS:
            raise ValueError("Synthetic revision row limit exceeded")
        raw = report.to_json()
        size += len(raw)
        if len(raw) > MAX_REPORT_BYTES or size > MAX_HISTORY_BYTES:
            raise ValueError("Oversized synthetic revision evidence")
        raw_reports.append(raw)
    return _manifest_from_json(tuple(raw_reports))


def _manifest_from_json(report_jsons: tuple[str, ...]) -> RevisionManifest:
    if (
        type(report_jsons) is not tuple
        or not 1 <= len(report_jsons) <= MAX_REVISIONS
        or any(type(raw) is not str or len(raw) > MAX_REPORT_BYTES for raw in report_jsons)
        or sum(map(len, report_jsons)) > MAX_HISTORY_BYTES
    ):
        raise ValueError("Invalid or oversized synthetic revision archive")
    fixture = ""
    entries: list[RevisionEntry] = []
    rows = 0
    for index, raw in enumerate(report_jsons, start=1):
        if not verify_batch_report_json(raw):
            raise ValueError("Invalid synthetic revision evidence")
        # The preceding reconstruction verifies all fields and canonical encoding.
        payload = json.loads(raw)
        if index == 1:
            fixture = payload["fixture_reference"]
        elif payload["fixture_reference"] != fixture:
            raise ValueError("All revisions must share one synthetic fixture reference")
        rows += payload["counts"]["input_rows"]
        if rows > MAX_HISTORY_ROWS:
            raise ValueError("Synthetic revision row limit exceeded")
        previous = entries[-1] if entries else None
        entries.append(
            RevisionEntry(
                index,
                previous.entry_sha256 if previous else None,
                hashlib.sha256(raw.encode("ascii")).hexdigest(),
                payload["input_sha256"],
                payload["counts"]["input_rows"],
                payload["has_findings"],
                previous is not None and previous.input_sha256 == payload["input_sha256"],
            )
        )
    return RevisionManifest(fixture, tuple(entries))


def _manifest_matches_anchor(manifest_json: str, expected_sha256: str) -> bool:
    if (
        type(manifest_json) is not str
        or len(manifest_json) > MAX_MANIFEST_BYTES
        or not _is_sha256(expected_sha256)
    ):
        return False
    try:
        return hashlib.sha256(manifest_json.encode("ascii")).hexdigest() == expected_sha256
    except UnicodeEncodeError:
        return False


def verify_revision_manifest(
    manifest_json: str,
    reports: tuple[BatchReport, ...],
    *,
    expected_sha256: str,
) -> bool:
    """Verify an ordered archive against independently retained manifest bytes.

    Missing, reordered, substituted or extended snapshots change the manifest.
    An attacker able to replace the retained digest can fabricate an archive;
    this is not trusted custody, a signature or an operational audit log.
    """
    if not _manifest_matches_anchor(manifest_json, expected_sha256):
        return False
    try:
        return build_revision_manifest(reports).to_json() == manifest_json
    except (AttributeError, TypeError, ValueError, RuntimeError, RecursionError):
        return False


def verify_revision_archive_json(
    manifest_json: str,
    report_jsons: tuple[str, ...],
    *,
    expected_sha256: str,
) -> bool:
    """Reconstruct an archived manifest directly from exact v2 report JSON.

    The original report objects are not needed. The caller supplies the
    retained digest separately; no file access or operational import occurs.
    """
    if not _manifest_matches_anchor(manifest_json, expected_sha256):
        return False
    try:
        return _manifest_from_json(report_jsons).to_json() == manifest_json
    except (TypeError, ValueError, RuntimeError, RecursionError):
        return False
