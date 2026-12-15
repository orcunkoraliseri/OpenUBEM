"""Clean-room occupancy, deep learning, and LLM/RLVR utilities for OpenUBEM.

This package hosts data-free, standalone modules ported from the same-owner
private companion repository ``GSSCanada`` (``occModeling``) under the
``Apache-2.0 OR MIT`` license. Zero survey microdata rows, codebooks, or
trained model weights are included.
"""

from __future__ import annotations

__all__ = [
    "diary_to_openubem_schedule",
    "household_codecs",
    "privacy_audit",
    "rlvr_rewards",
    "surrogate_models",
]
