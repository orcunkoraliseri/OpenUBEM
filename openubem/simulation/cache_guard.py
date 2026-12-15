"""SHA-256 simulation cache validation and eplusout.err size cap utilities."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any

_FINGERPRINT_FILENAME = ".openubem_run_fingerprint.json"


def file_sha256(path: Path) -> str:
    """Compute SHA-256 hex digest of a file using 1 MiB streaming chunks.

    Args:
        path: Path to the file to hash.

    Returns:
        Lowercase 64-character SHA-256 hex digest.
    """
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        while True:
            chunk = fh.read(1_048_576)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def compute_run_fingerprint(
    idf_path: Path,
    epw_path: Path,
    ep_version: str,
    extra_hashes: dict[str, str] | None = None,
) -> str:
    """Compute deterministic SHA-256 fingerprint across IDF, EPW, and engine.

    Args:
        idf_path: Path to EnergyPlus IDF or epJSON file.
        epw_path: Path to EPW weather file.
        ep_version: Pinned EnergyPlus version string.
        extra_hashes: Optional sorted mapping of auxiliary component digests.

    Returns:
        64-character SHA-256 hex fingerprint string.
    """
    payload = {
        "idf_sha256": file_sha256(Path(idf_path)),
        "epw_sha256": file_sha256(Path(epw_path)),
        "ep_version": str(ep_version),
        "extra_hashes": dict(sorted((extra_hashes or {}).items())),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def write_run_fingerprint(
    work_dir: Path,
    fingerprint: str,
    metadata: dict[str, Any] | None = None,
) -> Path:
    """Atomically write run fingerprint sidecar JSON inside work_dir.

    Args:
        work_dir: EnergyPlus run working directory.
        fingerprint: SHA-256 run fingerprint string.
        metadata: Optional metadata dictionary persisted alongside fingerprint.

    Returns:
        Path to the written fingerprint JSON file.
    """
    wd = Path(work_dir)
    wd.mkdir(parents=True, exist_ok=True)
    target = wd / _FINGERPRINT_FILENAME
    doc = {
        "schema_version": "1.0",
        "fingerprint": str(fingerprint),
        "metadata": dict(metadata or {}),
    }
    fd, tmp_name = tempfile.mkstemp(prefix=".fp_", suffix=".json", dir=str(wd))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=2, sort_keys=True)
        os.replace(tmp_name, target)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise
    return target


def is_fingerprint_current(work_dir: Path, expected_fingerprint: str) -> bool:
    """Return True iff work_dir has a valid fingerprint matching expected_fingerprint.

    Args:
        work_dir: EnergyPlus run working directory.
        expected_fingerprint: Expected 64-char SHA-256 fingerprint.

    Returns:
        Boolean indicating whether cached output matches current inputs.
    """
    fp_path = Path(work_dir) / _FINGERPRINT_FILENAME
    if not fp_path.is_file():
        return False
    try:
        data = json.loads(fp_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return str(data.get("fingerprint", "")) == str(expected_fingerprint)


def enforce_err_size_cap(
    err_path: Path,
    max_bytes: int = 30_000_000,
    head_bytes: int = 65_536,
    tail_bytes: int = 65_536,
) -> dict[str, Any]:
    """Atomically cap an oversized eplusout.err file keeping head and tail.

    Args:
        err_path: Path to EnergyPlus eplusout.err log file.
        max_bytes: Maximum allowed file size in bytes before truncation.
        head_bytes: Number of leading bytes preserved when truncating.
        tail_bytes: Number of trailing bytes preserved when truncating.

    Returns:
        Dictionary summarizing original_bytes, final_bytes, and truncated flag.
    """
    path = Path(err_path)
    if not path.is_file():
        return {
            "exists": False,
            "truncated": False,
            "original_bytes": 0,
            "final_bytes": 0,
        }
    if max_bytes <= 0:
        raise ValueError("max_bytes must be > 0")

    orig_size = path.stat().st_size
    if orig_size <= max_bytes:
        return {
            "exists": True,
            "truncated": False,
            "original_bytes": int(orig_size),
            "final_bytes": int(orig_size),
        }

    notice = (
        f"\n\n... [OPENUBEM TRUNCATED {orig_size} BYTES TO KEEP HEAD+TAIL "
        f"UNDER {max_bytes} BYTE CAP] ...\n\n"
    ).encode("utf-8")
    budget = max(0, int(max_bytes) - len(notice))
    keep_head = min(int(head_bytes), budget // 2)
    keep_tail = min(int(tail_bytes), budget - keep_head)
    with path.open("rb") as fh:
        head_chunk = fh.read(keep_head) if keep_head > 0 else b""
        if keep_tail > 0:
            fh.seek(max(0, orig_size - keep_tail))
            tail_chunk = fh.read(keep_tail)
        else:
            tail_chunk = b""

    capped_bytes = (head_chunk + notice + tail_chunk)[: int(max_bytes)]

    fd, tmp_name = tempfile.mkstemp(
        prefix=".err_cap_", suffix=".err", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(capped_bytes)
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise

    return {
        "exists": True,
        "truncated": True,
        "original_bytes": int(orig_size),
        "final_bytes": int(len(capped_bytes)),
    }
