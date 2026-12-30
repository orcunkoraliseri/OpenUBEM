"""NVIDIA card detection, error sorting and batch limits for the Windows run."""

from __future__ import annotations

import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

MIN_DRIVER_CUDA = (12, 0)
BUILD_CUDA = (12, 9)
DRIVER_ADVICE = (
    "Update the NVIDIA driver to version 576 or newer "
    "(nvidia.com/drivers, or ask university IT), then restart the PC."
)

FIRST_ZONE_CAP = 2_000
MAX_ZONE_CAP = 40_000
LAUNCH_SLOW_S = 1.0
LAUNCH_TARGET_S = 0.7
LAUNCH_FAST_S = 0.35

_CARD_DEAD = (
    "launch_timeout",
    "launchtimeout",
    "launch timed out",
    "launch_failed",
    "launchfailure",
    "unspecified launch failure",
    "context_is_destroyed",
    "contextisdestroyed",
    "context is destroyed",
    "cuda_error_unknown",
    "cudaerrorunknown",
    "illegal_address",
    "illegaladdress",
    "illegal memory access",
    "device_unavailable",
    "devicesunavailable",
    "device_uninitialized",
    "deviceuninitialized",
    "hardware_stack_error",
)
_CARD_MEMORY = (
    "out_of_memory",
    "out of memory",
    "outofmemory",
    "memoryallocation",
)


class CardUnavailable(RuntimeError):
    """No NVIDIA card can be used; the message is meant for the user."""


def _text(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}".lower()


def is_card_dead(exc: BaseException) -> bool:
    """Return ``True`` when the card cannot be used again by this process."""
    text = _text(exc)
    return any(mark in text for mark in _CARD_DEAD)


def is_out_of_memory(exc: BaseException) -> bool:
    """Return ``True`` when a smaller batch may succeed."""
    return isinstance(exc, MemoryError) or any(m in _text(exc) for m in _CARD_MEMORY)


def version_text(version: tuple[int, int] | None) -> str:
    """``(12, 4)`` as ``"12.4"``."""
    return "unknown" if version is None else f"{version[0]}.{version[1]}"


def _smi_path() -> str | None:
    found = shutil.which("nvidia-smi")
    if found:
        return found
    for root, tail in (
        ("SystemRoot", ("System32", "nvidia-smi.exe")),
        ("ProgramFiles", ("NVIDIA Corporation", "NVSMI", "nvidia-smi.exe")),
    ):
        base = os.environ.get(root)
        if base and Path(base, *tail).is_file():
            return str(Path(base, *tail))
    return None


def _run(cmd: list[str]) -> str:
    proc = subprocess.run(
        cmd, capture_output=True, text=True, errors="replace", timeout=60, check=False
    )
    return proc.stdout if proc.returncode == 0 else ""


def nvidia_smi() -> dict[str, Any] | None:
    """Ask ``nvidia-smi`` for driver, CUDA version and the first card.

    Returns:
        ``None`` when ``nvidia-smi`` is missing or finds no card.
    """
    exe = _smi_path()
    if exe is None:
        return None
    try:
        query = _run(
            [
                exe,
                "--query-gpu=name,driver_version,memory.total,memory.free",
                "--format=csv,noheader,nounits",
            ]
        )
        banner = _run([exe])
    except (OSError, subprocess.SubprocessError):
        return None
    lines = [line for line in query.splitlines() if line.strip()]
    if not lines:
        return None
    parts = [p.strip() for p in lines[0].rsplit(",", 3)]
    if len(parts) != 4:
        return None
    match = re.search(r"CUDA Version:\s*(\d+)\.(\d+)", banner)
    return {
        "name": parts[0],
        "driver": parts[1],
        "total_mb": _number(parts[2]),
        "free_mb": _number(parts[3]),
        "cuda": (int(match.group(1)), int(match.group(2))) if match else None,
        "count": len(lines),
    }


def _number(text: str) -> float | None:
    try:
        return float(text)
    except ValueError:
        return None


def cupy_card() -> dict[str, Any]:
    """Describe the card CuPy will use.

    Returns:
        ``name``, ``driver_cuda``, ``total``, ``free`` (bytes) and ``count``.

    Raises:
        CardUnavailable: With a plain message when the card cannot be used.
    """
    try:
        import cupy as cp
    except Exception as exc:
        raise CardUnavailable(
            "The card software (CuPy) did not load. Start the run with "
            f"run_eu_windows.bat so it gets installed. Detail: {exc}"
        ) from exc
    try:
        count = int(cp.cuda.runtime.getDeviceCount())
        if count < 1:
            raise RuntimeError("no CUDA device")
        raw = int(cp.cuda.runtime.driverGetVersion())
        driver = (raw // 1000, (raw % 1000) // 10)
        name = cp.cuda.runtime.getDeviceProperties(0)["name"]
        free, total = cp.cuda.runtime.memGetInfo()
    except Exception as exc:
        raise CardUnavailable(_no_card_message(exc)) from exc
    return {
        "name": name.decode() if isinstance(name, bytes) else str(name),
        "driver_cuda": driver,
        "total": int(total),
        "free": int(free),
        "count": count,
    }


def _no_card_message(exc: BaseException) -> str:
    smi = nvidia_smi()
    if smi is None:
        return (
            "No NVIDIA graphics card or driver was found on this PC. This run needs "
            f"an NVIDIA card. Detail: {exc}"
        )
    return (
        f"The card '{smi['name']}' is there but cannot be used (driver "
        f"{smi['driver']}, CUDA {version_text(smi['cuda'])}). {DRIVER_ADVICE} "
        f"Detail: {exc}"
    )


def driver_problem(driver_cuda: tuple[int, int]) -> str | None:
    """Plain message when the driver cannot run the pinned CUDA 12 package."""
    if driver_cuda >= MIN_DRIVER_CUDA:
        return None
    return (
        f"The NVIDIA driver is too old: it supports CUDA {version_text(driver_cuda)}, "
        f"this program needs CUDA 12. {DRIVER_ADVICE}"
    )


def card_problem() -> str | None:
    """Return ``None`` when the card is usable, else why it is not."""
    try:
        card = cupy_card()
    except CardUnavailable as exc:
        return str(exc)
    return driver_problem(card["driver_cuda"])


def total_ram_bytes() -> int | None:
    """Physical memory of the PC, or ``None`` when it cannot be read."""
    if sys.platform == "win32":

        class _Status(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                (name, ctypes.c_ulonglong)
                for name in (
                    "total",
                    "avail",
                    "total_page",
                    "avail_page",
                    "total_virtual",
                    "avail_virtual",
                    "avail_extended",
                )
            ]

        status = _Status()
        status.length = ctypes.sizeof(status)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return None
        return int(status.total)
    try:
        return int(os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE"))
    except (AttributeError, OSError, ValueError):
        return None


class LaunchGuard:
    """Zones per card batch, tuned so one launch stays well under 2 seconds.

    One launch is one simulated day for every home of the batch. Windows resets
    a card that drives a screen when a launch takes about 2 seconds, so the cap
    starts low, grows while launches are short and shrinks when they are long.
    A slow launch lowers the ceiling; fast launches at the ceiling raise it
    again, but never above ``hard``, the limit left by a batch that did not fit.
    The cap and the homes that stopped the card are kept in ``path``.
    """

    def __init__(self, path: Path | None = None, resume: bool = False) -> None:
        self.path = path
        self.zone_cap = FIRST_ZONE_CAP
        self.ceiling = MAX_ZONE_CAP
        self.hard = MAX_ZONE_CAP
        self.skip: dict[str, str] = {}
        self.max_launch_s = 0.0
        if path is None:
            return
        if not resume:
            path.unlink(missing_ok=True)
            return
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
            self.ceiling = max(1, int(state["ceiling"]))
            self.zone_cap = max(1, min(int(state["zone_cap"]), self.ceiling))
            self.skip = dict(state["skip"])
            self.hard = max(self.ceiling, int(state.get("hard", self.ceiling)))
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def observe(self, launch_s: float, zones: int) -> None:
        """Adjust the cap from the longest launch of a finished batch."""
        self.max_launch_s = max(self.max_launch_s, launch_s)
        if launch_s > LAUNCH_SLOW_S:
            self.zone_cap = max(1, int(zones * LAUNCH_TARGET_S / launch_s))
            self.ceiling = max(1, min(self.ceiling, zones))
        elif launch_s < LAUNCH_FAST_S and zones >= self.zone_cap // 2:
            if zones >= self.ceiling // 2 and self.zone_cap >= self.ceiling:
                self.ceiling = min(self.hard, int(self.ceiling * 1.5) + 1)
            self.zone_cap = min(self.ceiling, int(self.zone_cap * 1.5) + 1)
        self.save()

    def shrink(self, zones: int) -> None:
        """Cap future batches at ``zones`` after a batch that did not fit."""
        self.zone_cap = max(1, min(self.zone_cap, zones))
        self.ceiling = max(1, min(self.ceiling, int(zones * 1.5)))
        self.hard = self.ceiling
        self.save()

    def exclude(self, name: str, reason: str) -> None:
        """Do not send ``name`` to the card again; it stopped it on its own."""
        self.skip[name] = reason
        self.save()

    def save(self) -> None:
        if self.path is None:
            return
        state = {
            "zone_cap": self.zone_cap,
            "ceiling": self.ceiling,
            "hard": self.hard,
            "skip": self.skip,
        }
        try:
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(json.dumps(state), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            pass
