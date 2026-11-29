"""Percentage progress logging and JSON heartbeat tracking for simulations."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import sys
import time


class ProgressTracker:
    """Emit flushed percentage progress lines and optional JSON heartbeats.

    Designed for every OpenUBEM simulation run — including small smoke tests —
    so both interactive terminals and detached remote sessions (Google Colab,
    Kaggle, SLURM) expose real-time completion percentages.
    """

    def __init__(
        self,
        stage: str,
        total: int,
        *,
        unit: str = "items",
        status_path: Path | None = None,
        mirror_path: Path | None = None,
        heartbeat_interval_s: float = 10.0,
    ) -> None:
        """Initialize a progress tracker for a simulation stage.

        Args:
            stage: Short stage name printed in log lines (e.g. ``"load"``).
            total: Total work units expected in this stage (clamped to >= 1).
            unit: Human-readable unit label (e.g. ``"buildings"``, ``"runs"``).
            status_path: Optional local JSON file updated atomically.
            mirror_path: Optional secondary JSON path (e.g. Google Drive sync).
            heartbeat_interval_s: Minimum interval between heartbeat file writes
                for intermediate updates; start and finish always write.
        """
        self.stage: str = stage
        self.total: int = max(1, int(total))
        self.unit: str = unit
        self.status_path: Path | None = status_path
        self.mirror_path: Path | None = mirror_path
        self.heartbeat_interval_s: float = max(0.0, float(heartbeat_interval_s))
        self.completed: int = 0
        self.start_time: float = time.perf_counter()
        self._last_write_time: float = 0.0
        self.update(0, detail="started", force_heartbeat=True)

    def _format_eta(self, completed: int, elapsed: float) -> float | None:
        """Estimate remaining seconds based on average throughput."""
        if completed <= 0 or completed >= self.total:
            return 0.0 if completed >= self.total else None
        rate = completed / max(elapsed, 1.0e-9)
        return max(0.0, (self.total - completed) / rate)

    def _write_heartbeat(
        self,
        *,
        completed: int,
        percent: float,
        elapsed: float,
        eta_s: float | None,
        detail: str,
        done: bool,
    ) -> None:
        """Atomically persist progress JSON to local and optional mirror paths."""
        if self.status_path is None and self.mirror_path is None:
            return
        payload = {
            "stage": self.stage,
            "unit": self.unit,
            "completed": completed,
            "total": self.total,
            "percent": round(percent, 2),
            "elapsed_s": round(elapsed, 2),
            "eta_s": None if eta_s is None else round(eta_s, 2),
            "done": done,
            "detail": detail,
            "updated_utc": datetime.now(timezone.utc).isoformat(),
        }
        raw = json.dumps(payload, indent=2) + "\n"
        if self.status_path is not None:
            self.status_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.status_path.with_suffix(self.status_path.suffix + ".tmp")
            tmp.write_text(raw, encoding="utf-8")
            os.replace(tmp, self.status_path)
        if self.mirror_path is not None:
            self.mirror_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_m = self.mirror_path.with_suffix(self.mirror_path.suffix + ".tmp")
            if self.status_path is not None and self.status_path.is_file():
                shutil.copy2(self.status_path, tmp_m)
            else:
                tmp_m.write_text(raw, encoding="utf-8")
            os.replace(tmp_m, self.mirror_path)

    def update(
        self,
        completed: int,
        *,
        detail: str = "",
        force_heartbeat: bool = False,
    ) -> None:
        """Record completed count, print flushed percentage, and sync heartbeat.

        Args:
            completed: Cumulative completed units so far.
            detail: Optional contextual note (e.g. active scenario cell).
            force_heartbeat: Force immediate JSON write regardless of throttle.
        """
        self.completed = max(0, min(self.total, int(completed)))
        now = time.perf_counter()
        elapsed = now - self.start_time
        pct = 100.0 * self.completed / self.total
        eta_s = self._format_eta(self.completed, elapsed)
        eta_str = "--" if eta_s is None else f"{eta_s:.1f}s"
        suffix = f" | {detail}" if detail else ""
        print(
            f"[{self.stage}] {self.completed}/{self.total} {self.unit} "
            f"({pct:5.1f}%) | elapsed={elapsed:.1f}s | eta={eta_str}{suffix}",
            file=sys.stdout,
            flush=True,
        )
        done = self.completed >= self.total
        should_write = (
            force_heartbeat
            or done
            or (now - self._last_write_time) >= self.heartbeat_interval_s
        )
        if should_write:
            self._write_heartbeat(
                completed=self.completed,
                percent=pct,
                elapsed=elapsed,
                eta_s=eta_s,
                detail=detail,
                done=done,
            )
            self._last_write_time = now

    def finish(self, detail: str = "done") -> None:
        """Mark the stage 100% complete and flush final heartbeat."""
        self.update(self.total, detail=detail, force_heartbeat=True)
