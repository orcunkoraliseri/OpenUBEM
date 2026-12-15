"""Household time-use codecs and strict completion parsers.

Clean-room port of the 8-state activity ontology and five 10-minute household
schedule codecs (four fully reversible: ``SyncBlock-24``, ``Slot-144``,
``SeqMember-144``, ``IndepMember-144``; plus the ATUS respondent-and-co-presence
codec ``SyncBlock-24-ATUS``, where unobserved partner states decode as ``-1``)
from the same-owner companion project ``GSSCanada``. Supports synthetic
demonstration schedules and optional ``occ_rs`` acceleration with pure-Python
fallback.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import os
import re
from typing import Any, Sequence

import numpy as np

try:
    import occ_rs as _OCC_RS
except ImportError:
    _OCC_RS = None

STATES: list[str] = [
    "SLP",
    "ACT_PC",
    "EAT_HOME",
    "DOM",
    "HOME_ACT",
    "TRAVEL",
    "WORK_EDU",
    "OUT_LEIS",
]
S2I: dict[str, int] = {state: idx for idx, state in enumerate(STATES)}
SLOT_LETTERS: list[str] = ["S", "P", "E", "D", "H", "T", "W", "O"]
L2I: dict[str, int] = {letter: idx for idx, letter in enumerate(SLOT_LETTERS)}
HOME_STATES: tuple[str, ...] = ("SLP", "ACT_PC", "EAT_HOME", "DOM", "HOME_ACT")
AWAY_STATES: tuple[str, ...] = ("TRAVEL", "WORK_EDU", "OUT_LEIS")
HOME_IDX: np.ndarray = np.array([S2I[state] for state in HOME_STATES])
AWAY_IDX: np.ndarray = np.array([S2I[state] for state in AWAY_STATES])
IS_HOME: np.ndarray = np.zeros(8, dtype=bool)
IS_HOME[HOME_IDX] = True
SLP: int = S2I["SLP"]
ACT_PC: int = S2I["ACT_PC"]

N_SLOTS: int = 144
N_BLOCKS: int = 6
BLOCK_LEN: int = 24
GRID_START_MIN: int = 240

COP: list[str] = [
    "WITH_R_HOME",
    "WITH_R_AWAY",
    "SEPARATE_WAKING",
    "NA_SLEEP_PC",
]
C2I: dict[str, int] = {state: idx for idx, state in enumerate(COP)}

AGE_BANDS: list[str] = ["10-24", "25-44", "45-64", "65+"]
AGE_RANK: dict[str, int] = {band: idx for idx, band in enumerate(AGE_BANDS)}
SEXES: list[str] = ["F", "M"]
EMPS: list[str] = ["FT", "PT", "NW"]
DAYS: list[str] = ["Wkday", "Sat", "Sun"]

EVE_JOINT_SLOTS: np.ndarray = np.arange(90, 114)
LATE_SLOTS: np.ndarray = np.arange(96, 144)

_PARSE_BATCH_CROSSOVER_N: int = 4

BLOCK_TIMES: list[str] = [
    "04:00-08:00",
    "08:00-12:00",
    "12:00-16:00",
    "16:00-20:00",
    "20:00-00:00",
    "00:00-04:00",
]
STATE_ALT: str = "|".join(STATES)
COP_ALT: str = "|".join(COP)
RUN8: str = rf"(?:{STATE_ALT})\*[1-9]\d{{0,2}}"
RUNC: str = rf"(?:{COP_ALT})\*[1-9]\d{{0,2}}"
SEG8_RE: re.Pattern[str] = re.compile(rf"^{RUN8}(?: {RUN8})*$")
SEGC_RE: re.Pattern[str] = re.compile(rf"^{RUNC}(?: {RUNC})*$")
RUNTOK_RE: re.Pattern[str] = re.compile(r"([A-Z_]+)\*(\d+)")
SLOT_BLOCK_RE: re.Pattern[str] = re.compile(rf"^[{''.join(SLOT_LETTERS)}]{{24}}$")
HEADER_RE: re.Pattern[str] = re.compile(
    r"^<HH_PROMPT> day=(Wkday|Sat|Sun) \| n_members=(\d+)"
    r"((?: \| M\d+:age=[^,|]+,sex=[FM],emp=(?:FT|PT|NW))+) </HH_PROMPT>$"
)
MEMBER_RE: re.Pattern[str] = re.compile(
    r"M(\d+):age=([^,|]+),sex=([FM]),emp=(FT|PT|NW)"
)
ATUS_HEADER_RE: re.Pattern[str] = re.compile(
    r"^<HH_PROMPT> day=(Wkday|Sat|Sun) "
    r"\| R:age=([^,|]+),sex=([FM]),emp=(FT|PT|NW) "
    r"\| P:age=([^,|]+),sex=([FM]),emp=(FT|PT|NW) </HH_PROMPT>$"
)
INDEP_HEADER_RE: re.Pattern[str] = re.compile(
    r"^<M_PROMPT> day=(Wkday|Sat|Sun) "
    r"\| age=([^,|]+),sex=([FM]),emp=(FT|PT|NW) </M_PROMPT>$"
)
_BLOCK_LINE_RE: re.Pattern[str] = re.compile(
    r"^\[B([1-6]) (\d\d:\d\d-\d\d:\d\d)\] (.*)$"
)

CODECS: tuple[str, ...] = (
    "SyncBlock-24",
    "SyncBlock-24-ATUS",
    "Slot-144",
    "SeqMember-144",
    "IndepMember-144",
)


class DecodeError(Exception):
    """Raised when a serialized household prompt or completion is invalid."""


@dataclass
class ParseResult:
    """Result container returned by strict non-raising completion parsers."""

    ok: bool
    valid_cells: int
    total_cells: int
    states: np.ndarray | None = None
    copres: np.ndarray | None = None
    reason: str = ""


def _occ_backend() -> str:
    """Resolve optional ``occ_rs`` dispatch mode, failing closed if absent."""
    default_mode = "auto" if _OCC_RS is not None else "python"
    mode = os.environ.get("OCC_BACKEND", default_mode).strip().lower()
    if mode not in ("auto", "python", "rust", "shadow"):
        raise ValueError(f"Unsupported OCC_BACKEND={mode!r}")
    if _OCC_RS is None:
        if mode in ("rust", "shadow"):
            raise RuntimeError(
                f"OCC_BACKEND={mode!r} requires optional 'occ_rs' extension, "
                "which is not installed"
            )
        return "python"
    return mode


def age_band(age: int) -> str:
    """Map an integer age (>= 10) to one of the four canonical age bands.

    Args:
        age: Person age in years (must be >= 10).

    Returns:
        Age band label (``"10-24"``, ``"25-44"``, ``"45-64"``, or ``"65+"``).

    Raises:
        ValueError: If ``age < 10``.
    """
    if age < 10:
        raise ValueError("age under 10 has no band")
    if age <= 24:
        return "10-24"
    if age <= 44:
        return "25-44"
    if age <= 64:
        return "45-64"
    return "65+"


def rle(arr: np.ndarray | Sequence[int], names: Sequence[str]) -> str:
    """Run-length encode a 1D integer state sequence using ``STATE*len`` tokens.

    Args:
        arr: 1D sequence of integer state indices.
        names: Vocabulary mapping integer indices to token names.

    Returns:
        Space-delimited run-length encoded string.
    """
    arr_np = np.asarray(arr)
    idx = np.flatnonzero(np.diff(arr_np)) + 1
    starts = np.concatenate([[0], idx])
    ends = np.concatenate([idx, [len(arr_np)]])
    return " ".join(
        f"{names[int(arr_np[s])]}*{e - s}" for s, e in zip(starts, ends)
    )


def parse_runs(
    seg: str,
    names_index: dict[str, int],
    expected_sum: int,
) -> np.ndarray | None:
    """Parse ``STATE*len`` tokens into an int8 array of fixed length.

    Args:
        seg: Space-delimited run-length encoded segment.
        names_index: Mapping from token names to integer state indices.
        expected_sum: Required sum of run lengths.

    Returns:
        1D ``np.int8`` array of length ``expected_sum``, or ``None`` if invalid.
    """
    out: list[int] = []
    tot = 0
    for tok in seg.split(" "):
        match = RUNTOK_RE.fullmatch(tok)
        if not match or match.group(1) not in names_index:
            return None
        count = int(match.group(2))
        if count < 1:
            return None
        tot += count
        if tot > expected_sum:
            return None
        out.extend([names_index[match.group(1)]] * count)
    if tot != expected_sum:
        return None
    return np.array(out, dtype=np.int8)


def hh_header(h: dict[str, Any]) -> str:
    """Format the multi-member household prompt header.

    Args:
        h: Household dictionary with ``day``, ``K``, ``band``, ``sex``, ``emp``.

    Returns:
        Canonical ``<HH_PROMPT> ... </HH_PROMPT>`` string.
    """
    parts = [f"<HH_PROMPT> day={h['day']} | n_members={h['K']}"]
    for member_idx in range(h["K"]):
        band = AGE_BANDS[int(h["band"][member_idx])]
        sex = SEXES[int(h["sex"][member_idx])]
        emp = EMPS[int(h["emp"][member_idx])]
        parts.append(f"M{member_idx + 1}:age={band},sex={sex},emp={emp}")
    return " | ".join(parts) + " </HH_PROMPT>"


def atus_header(h: dict[str, Any]) -> str:
    """Format the two-member respondent/partner ATUS prompt header.

    Args:
        h: Household dictionary with at least two member demographic entries.

    Returns:
        Canonical ATUS ``<HH_PROMPT> ... </HH_PROMPT>`` string.
    """
    resp = (
        f"R:age={AGE_BANDS[int(h['band'][0])]},"
        f"sex={SEXES[int(h['sex'][0])]},"
        f"emp={EMPS[int(h['emp'][0])]}"
    )
    partner = (
        f"P:age={AGE_BANDS[int(h['band'][1])]},"
        f"sex={SEXES[int(h['sex'][1])]},"
        f"emp={EMPS[int(h['emp'][1])]}"
    )
    return f"<HH_PROMPT> day={h['day']} | {resp} | {partner} </HH_PROMPT>"


def member_header(h: dict[str, Any], j: int) -> str:
    """Format a single-member independent prompt header.

    Args:
        h: Household dictionary with demographic index arrays.
        j: Zero-based member index.

    Returns:
        Canonical ``<M_PROMPT> ... </M_PROMPT>`` string.
    """
    band = AGE_BANDS[int(h["band"][j])]
    sex = SEXES[int(h["sex"][j])]
    emp = EMPS[int(h["emp"][j])]
    return (
        f"<M_PROMPT> day={h['day']} "
        f"| age={band},sex={sex},emp={emp} </M_PROMPT>"
    )


def prompt_of(h: dict[str, Any], codec: str) -> str:
    """Return the serialized prompt header for a household under ``codec``.

    Args:
        h: Household dictionary.
        codec: Target codec name from ``CODECS``.

    Returns:
        Prompt header string.

    Raises:
        ValueError: If ``codec`` is unrecognized.
    """
    if codec in ("SyncBlock-24", "Slot-144", "SeqMember-144"):
        return hh_header(h)
    if codec == "SyncBlock-24-ATUS":
        return atus_header(h)
    if codec == "IndepMember-144":
        return member_header(h, 0)
    raise ValueError(codec)


def completion_of(h: dict[str, Any], codec: str) -> str:
    """Serialize a household activity matrix into a target codec completion.

    Args:
        h: Household dictionary containing ``states`` (and ``copres`` for ATUS).
        codec: Target codec name from ``CODECS``.

    Returns:
        Completion string ending with ``<END_HH>`` or ``<END_M>``.

    Raises:
        ValueError: If ``codec`` is unrecognized.
    """
    st = np.asarray(h["states"])
    k_members = h["K"]
    if codec == "SyncBlock-24":
        lines = []
        for blk in range(N_BLOCKS):
            sl = slice(blk * BLOCK_LEN, (blk + 1) * BLOCK_LEN)
            segs = [
                f"M{j + 1}: {rle(st[j, sl], STATES)}" for j in range(k_members)
            ]
            lines.append(f"[B{blk + 1} {BLOCK_TIMES[blk]}] " + " | ".join(segs))
        return "\n".join(lines) + " <END_HH>"
    if codec == "Slot-144":
        lines = []
        for blk in range(N_BLOCKS):
            sl = slice(blk * BLOCK_LEN, (blk + 1) * BLOCK_LEN)
            segs = [
                f"M{j + 1}: " + "".join(SLOT_LETTERS[int(s)] for s in st[j, sl])
                for j in range(k_members)
            ]
            lines.append(f"[B{blk + 1} {BLOCK_TIMES[blk]}] " + " | ".join(segs))
        return "\n".join(lines) + " <END_HH>"
    if codec == "SeqMember-144":
        body = " | ".join(
            f"M{j + 1}: {rle(st[j], STATES)}" for j in range(k_members)
        )
        return body + " <END_HH>"
    if codec == "IndepMember-144":
        return rle(st[0], STATES) + " <END_M>"
    if codec == "SyncBlock-24-ATUS":
        cp = np.asarray(h["copres"])
        lines = []
        for blk in range(N_BLOCKS):
            sl = slice(blk * BLOCK_LEN, (blk + 1) * BLOCK_LEN)
            lines.append(
                f"[B{blk + 1} {BLOCK_TIMES[blk]}] "
                f"R: {rle(st[0, sl], STATES)} | CO_P: {rle(cp[sl], COP)}"
            )
        return "\n".join(lines) + " <END_HH>"
    raise ValueError(codec)


def encode(h: dict[str, Any], codec: str) -> str:
    """Encode a household into ``prompt + '\\n' + completion`` under ``codec``.

    Args:
        h: Household dictionary.
        codec: Target codec name from ``CODECS``.

    Returns:
        Full serialized prompt-and-completion string.
    """
    return prompt_of(h, codec) + "\n" + completion_of(h, codec)


def _split_members(body: str, k_members: int) -> list[str] | None:
    """Split ``'M1: ... | M2: ...'`` into ``k_members`` ordered segments."""
    parts = body.split(" | ")
    if len(parts) != k_members:
        return None
    segs: list[str] = []
    for j, part in enumerate(parts):
        prefix = f"M{j + 1}: "
        if not part.startswith(prefix):
            return None
        segs.append(part[len(prefix) :])
    return segs


def parse_completion(text: str, k_members: int, codec: str) -> ParseResult:
    """Strictly parse a model completion for ``k_members`` without raising.

    Args:
        text: Completion text following the prompt newline.
        k_members: Expected number of household members (must be ``2`` for
            ``SyncBlock-24-ATUS``).
        codec: Expected codec name from ``CODECS``.

    Returns:
        ``ParseResult`` with ``ok``, cell counts, and decoded arrays if valid.
    """
    try:
        return _parse_completion(text, k_members, codec)
    except Exception as exc:
        return ParseResult(
            ok=False,
            valid_cells=0,
            total_cells=6 * k_members,
            reason=f"exception {type(exc).__name__}",
        )


def parse_completions_batch(
    texts: Sequence[str],
    k_members: int,
    codec: str,
) -> list[ParseResult]:
    """Parse a batch of completions with optional ``occ_rs`` acceleration.

    Args:
        texts: Sequence of completion strings.
        k_members: Number of members per household.
        codec: Codec name from ``CODECS``.

    Returns:
        List of ``ParseResult`` objects aligned with ``texts``.
    """
    n_items = len(texts)
    if n_items == 0:
        return []
    k_int = int(k_members)
    mode = _occ_backend()
    use_rs = codec in CODECS and (
        mode == "rust"
        or mode == "shadow"
        or (mode == "auto" and n_items >= _PARSE_BATCH_CROSSOVER_N)
    )
    if not use_rs:
        return [parse_completion(txt, k_int, codec) for txt in texts]

    rs_raw = _OCC_RS.rlvr.parse_syncblock_batch(list(texts), k_int, codec)
    ok_arr = rs_raw["ok"]
    vc_arr = rs_raw["valid_cells"]
    tc_arr = rs_raw["total_cells"]
    st_arr = rs_raw["states"]
    cp_arr = rs_raw.get("copres")
    is_atus = codec == "SyncBlock-24-ATUS"

    rs_out: list[ParseResult] = []
    for idx in range(n_items):
        ok_i = bool(ok_arr[idx])
        states_i = (
            np.array(st_arr[idx], dtype=np.int8, copy=True) if ok_i else None
        )
        copres_i = (
            np.array(cp_arr[idx], dtype=np.int8, copy=True)
            if (ok_i and is_atus and cp_arr is not None)
            else None
        )
        rs_out.append(
            ParseResult(
                ok=ok_i,
                valid_cells=int(vc_arr[idx]),
                total_cells=int(tc_arr[idx]),
                states=states_i,
                copres=copres_i,
                reason="" if ok_i else "grammar",
            )
        )

    if mode == "shadow":
        py_out = [parse_completion(txt, k_int, codec) for txt in texts]
        for idx, (py_res, rs_res) in enumerate(zip(py_out, rs_out)):
            if (
                py_res.ok != rs_res.ok
                or py_res.valid_cells != rs_res.valid_cells
                or py_res.total_cells != rs_res.total_cells
            ):
                raise AssertionError(
                    f"parse_completions_batch({codec}) metadata mismatch at "
                    f"{idx}: py={py_res} rs={rs_res}"
                )
            if py_res.ok:
                if not np.array_equal(py_res.states, rs_res.states):
                    raise AssertionError(
                        f"parse_completions_batch({codec}) states mismatch at {idx}"
                    )
                if is_atus and not np.array_equal(py_res.copres, rs_res.copres):
                    raise AssertionError(
                        f"parse_completions_batch({codec}) copres mismatch at {idx}"
                    )
    return rs_out


def _parse_completion(text: str, k_members: int, codec: str) -> ParseResult:
    """Internal strict parser for the four full codecs plus ATUS co-presence."""
    if codec == "SyncBlock-24-ATUS" and int(k_members) != 2:
        return ParseResult(
            ok=False,
            valid_cells=0,
            total_cells=12,
            reason="ATUS requires k_members=2",
        )
    total = 6 * k_members if codec != "SyncBlock-24-ATUS" else 6 * 2
    if codec == "IndepMember-144":
        total = 6
        if not text.endswith(" <END_M>"):
            return ParseResult(False, 0, total, reason="no END_M")
        body = text[: -len(" <END_M>")]
        arr = parse_runs(body, S2I, N_SLOTS) if SEG8_RE.match(body) else None
        if arr is None:
            return ParseResult(False, 0, total, reason="bad member runs")
        return ParseResult(True, 6, 6, states=arr[None, :])

    if codec == "SeqMember-144":
        if not text.endswith(" <END_HH>"):
            return ParseResult(False, 0, total, reason="no END_HH")
        segs = _split_members(text[: -len(" <END_HH>")], k_members)
        if segs is None:
            return ParseResult(False, 0, total, reason="member count or order")
        out = np.full((k_members, N_SLOTS), -1, np.int8)
        cells = 0
        for j, seg in enumerate(segs):
            arr = parse_runs(seg, S2I, N_SLOTS) if SEG8_RE.match(seg) else None
            if arr is not None:
                out[j] = arr
                cells += 6
        return ParseResult(
            cells == total,
            cells,
            total,
            states=out if cells == total else None,
        )

    if not text.endswith(" <END_HH>"):
        body_text = text
        end_ok = False
    else:
        body_text = text[: -len(" <END_HH>")]
        end_ok = True

    lines = body_text.split("\n")
    out_rows = k_members if codec != "SyncBlock-24-ATUS" else 1
    out = np.full((out_rows, N_SLOTS), -1, np.int8)
    cop = np.full(N_SLOTS, -1, np.int8) if codec == "SyncBlock-24-ATUS" else None
    cells = 0
    all_ok = end_ok and len(lines) == N_BLOCKS
    for blk, line in enumerate(lines[:N_BLOCKS]):
        match = _BLOCK_LINE_RE.match(line)
        if (
            not match
            or int(match.group(1)) != blk + 1
            or match.group(2) != BLOCK_TIMES[blk]
        ):
            all_ok = False
            continue
        body = match.group(3)
        sl = slice(blk * BLOCK_LEN, (blk + 1) * BLOCK_LEN)
        if codec == "SyncBlock-24":
            segs = _split_members(body, k_members)
            if segs is None:
                all_ok = False
                continue
            for j, seg in enumerate(segs):
                arr = (
                    parse_runs(seg, S2I, BLOCK_LEN)
                    if SEG8_RE.match(seg)
                    else None
                )
                if arr is None:
                    all_ok = False
                else:
                    out[j, sl] = arr
                    cells += 1
        elif codec == "Slot-144":
            segs = _split_members(body, k_members)
            if segs is None:
                all_ok = False
                continue
            for j, seg in enumerate(segs):
                if SLOT_BLOCK_RE.match(seg):
                    out[j, sl] = [L2I[ch] for ch in seg]
                    cells += 1
                else:
                    all_ok = False
        elif codec == "SyncBlock-24-ATUS":
            parts = body.split(" | ")
            if (
                len(parts) != 2
                or not parts[0].startswith("R: ")
                or not parts[1].startswith("CO_P: ")
            ):
                all_ok = False
                continue
            r_seg, c_seg = parts[0][3:], parts[1][6:]
            arr = (
                parse_runs(r_seg, S2I, BLOCK_LEN)
                if SEG8_RE.match(r_seg)
                else None
            )
            c_arr = (
                parse_runs(c_seg, C2I, BLOCK_LEN)
                if SEGC_RE.match(c_seg)
                else None
            )
            if arr is not None:
                out[0, sl] = arr
                cells += 1
            if c_arr is not None and cop is not None:
                cop[sl] = c_arr
                cells += 1
            if arr is None or c_arr is None:
                all_ok = False
        else:
            raise ValueError(codec)

    if len(lines) != N_BLOCKS:
        all_ok = False

    if codec == "SyncBlock-24-ATUS" and all_ok and cop is not None:
        resp = out[0]
        sleepy = (resp == S2I["SLP"]) | (resp == S2I["ACT_PC"])
        home = IS_HOME[resp]
        na_mask = cop == C2I["NA_SLEEP_PC"]
        wh_mask = cop == C2I["WITH_R_HOME"]
        wa_mask = cop == C2I["WITH_R_AWAY"]
        aligned = (
            (na_mask == sleepy).all()
            and (~wh_mask | home).all()
            and (~wa_mask | ~home).all()
        )
        if not aligned:
            return ParseResult(
                False,
                cells,
                total,
                states=None,
                copres=None,
                reason="CO_P alignment",
            )
    return ParseResult(
        all_ok,
        cells,
        total,
        states=out if all_ok else None,
        copres=cop if (all_ok and cop is not None) else None,
        reason="" if all_ok else "grammar",
    )


def decode(text: str, codec: str) -> dict[str, Any]:
    """Decode a full serialized string into a household dictionary.

    Args:
        text: Prompt header, newline, and completion string.
        codec: Codec name from ``CODECS``.

    Returns:
        Household dictionary with ``day``, ``K``, ``band``, ``sex``, ``emp``,
        ``states``, and ``copres``.

    Raises:
        DecodeError: If the prompt header or completion violates ``codec`` rules.
        ValueError: If ``codec`` is unrecognized.
    """
    if "\n" not in text:
        raise DecodeError("no newline between prompt and completion")
    prompt, comp = text.split("\n", 1)
    if codec in ("SyncBlock-24", "Slot-144", "SeqMember-144"):
        match = HEADER_RE.match(prompt)
        if not match:
            raise DecodeError("bad HH prompt")
        k_members = int(match.group(2))
        members = MEMBER_RE.findall(match.group(3))
        if len(members) != k_members or [int(x[0]) for x in members] != list(
            range(1, k_members + 1)
        ):
            raise DecodeError("member header count or order")
        band = np.array([AGE_BANDS.index(x[1]) for x in members], np.int8)
        sex = np.array([SEXES.index(x[2]) for x in members], np.int8)
        emp = np.array([EMPS.index(x[3]) for x in members], np.int8)
        parsed = parse_completion(comp, k_members, codec)
        if not parsed.ok:
            raise DecodeError("bad completion: " + parsed.reason)
        return {
            "day": match.group(1),
            "K": k_members,
            "band": band,
            "sex": sex,
            "emp": emp,
            "states": parsed.states,
            "copres": None,
        }
    if codec == "SyncBlock-24-ATUS":
        match = ATUS_HEADER_RE.match(prompt)
        if not match:
            raise DecodeError("bad ATUS prompt")
        groups = match.groups()
        band = np.array(
            [AGE_BANDS.index(groups[1]), AGE_BANDS.index(groups[4])], np.int8
        )
        sex = np.array([SEXES.index(groups[2]), SEXES.index(groups[5])], np.int8)
        emp = np.array([EMPS.index(groups[3]), EMPS.index(groups[6])], np.int8)
        parsed = parse_completion(comp, 2, codec)
        if not parsed.ok or parsed.states is None:
            raise DecodeError("bad completion: " + parsed.reason)
        states = np.full((2, N_SLOTS), -1, np.int8)
        states[0] = parsed.states[0]
        return {
            "day": groups[0],
            "K": 2,
            "band": band,
            "sex": sex,
            "emp": emp,
            "states": states,
            "copres": parsed.copres,
        }
    if codec == "IndepMember-144":
        match = INDEP_HEADER_RE.match(prompt)
        if not match:
            raise DecodeError("bad M prompt")
        groups = match.groups()
        parsed = parse_completion(comp, 1, codec)
        if not parsed.ok:
            raise DecodeError("bad completion: " + parsed.reason)
        return {
            "day": groups[0],
            "K": 1,
            "band": np.array([AGE_BANDS.index(groups[1])], np.int8),
            "sex": np.array([SEXES.index(groups[2])], np.int8),
            "emp": np.array([EMPS.index(groups[3])], np.int8),
            "states": parsed.states,
            "copres": None,
        }
    raise ValueError(codec)


def households_equal(
    a: dict[str, Any],
    b: dict[str, Any],
    codec: str,
) -> bool:
    """Check round-trip equality over the fields carried by ``codec``.

    Args:
        a: First household dictionary.
        b: Second household dictionary.
        codec: Codec name from ``CODECS``.

    Returns:
        ``True`` if all demographic and trajectory arrays carried by ``codec``
        match identically.
    """
    if a["day"] != b["day"] or int(a["K"]) != int(b["K"]):
        return False
    k_members = int(a["K"])
    for key in ("band", "sex", "emp"):
        if not np.array_equal(
            np.asarray(a[key])[:k_members], np.asarray(b[key])[:k_members]
        ):
            return False
    if codec == "SyncBlock-24-ATUS":
        if not np.array_equal(
            np.asarray(a["states"])[0], np.asarray(b["states"])[0]
        ):
            return False
        return bool(
            np.array_equal(np.asarray(a["copres"]), np.asarray(b["copres"]))
        )
    return bool(
        np.array_equal(
            np.asarray(a["states"])[:k_members],
            np.asarray(b["states"])[:k_members],
        )
    )


def make_synthetic_household(
    k_members: int = 2,
    day: str = "Wkday",
    seed: int = 42,
    include_copres: bool = False,
) -> dict[str, Any]:
    """Generate a deterministic synthetic household schedule for tests and demos.

    Args:
        k_members: Number of household members (>= 1).
        day: Day type (``"Wkday"``, ``"Sat"``, or ``"Sun"``).
        seed: Random seed controlling variation across members.
        include_copres: Whether to populate structurally valid ATUS ``copres``.

    Returns:
        Household dictionary compatible with ``encode`` and ``diary_to_8760``.
    """
    if k_members < 1:
        raise ValueError("k_members must be >= 1")
    if day not in DAYS:
        raise ValueError(f"Unsupported day={day!r}; expected {DAYS}")
    rng = np.random.RandomState(seed)
    states = np.zeros((k_members, N_SLOTS), dtype=np.int8)
    for j in range(k_members):
        wake_slot = int(16 + rng.randint(0, 6))
        depart_slot = int(wake_slot + 4 + rng.randint(0, 4))
        return_slot = int(76 + rng.randint(0, 12))
        bed_slot = int(112 + rng.randint(0, 8))
        states[j, :wake_slot] = SLP
        states[j, wake_slot : wake_slot + 2] = ACT_PC
        states[j, wake_slot + 2 : depart_slot] = S2I["EAT_HOME"]
        if day == "Wkday" and (j == 0 or rng.rand() < 0.7):
            states[j, depart_slot : depart_slot + 3] = S2I["TRAVEL"]
            states[j, depart_slot + 3 : return_slot - 3] = S2I["WORK_EDU"]
            states[j, return_slot - 3 : return_slot] = S2I["TRAVEL"]
        else:
            states[j, depart_slot:return_slot] = S2I["DOM"]
        states[j, return_slot : return_slot + 4] = S2I["EAT_HOME"]
        states[j, return_slot + 4 : bed_slot] = S2I["HOME_ACT"]
        states[j, bed_slot:] = SLP

    copres: np.ndarray | None = None
    if include_copres:
        resp = states[0]
        copres = np.empty(N_SLOTS, dtype=np.int8)
        for t in range(N_SLOTS):
            if resp[t] in (SLP, ACT_PC):
                copres[t] = C2I["NA_SLEEP_PC"]
            elif IS_HOME[resp[t]]:
                if k_members >= 2 and IS_HOME[states[1, t]]:
                    copres[t] = C2I["WITH_R_HOME"]
                else:
                    copres[t] = C2I["SEPARATE_WAKING"]
            else:
                copres[t] = C2I["WITH_R_AWAY"]

    return {
        "day": day,
        "K": k_members,
        "band": rng.randint(0, len(AGE_BANDS), size=k_members, dtype=np.int8),
        "sex": rng.randint(0, len(SEXES), size=k_members, dtype=np.int8),
        "emp": rng.randint(0, len(EMPS), size=k_members, dtype=np.int8),
        "states": states,
        "copres": copres,
    }


def main(argv: Sequence[str] | None = None) -> int:
    """Run CLI round-trip verification over synthetic household codecs."""
    parser = argparse.ArgumentParser(
        description="Verify reversible household time-use codecs on synthetic data."
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Run deterministic synthetic round-trip demo across codecs.",
    )
    parser.add_argument(
        "--codec",
        default="all",
        choices=("all", *CODECS),
        help="Specific codec to verify, or 'all'.",
    )
    args = parser.parse_args(argv)
    if not args.demo:
        parser.print_help()
        return 0

    targets = CODECS if args.codec == "all" else (args.codec,)
    for codec in targets:
        if codec == "IndepMember-144":
            hh = make_synthetic_household(k_members=1, day="Wkday", seed=11)
        elif codec == "SyncBlock-24-ATUS":
            hh = make_synthetic_household(
                k_members=2, day="Sat", seed=17, include_copres=True
            )
        else:
            hh = make_synthetic_household(k_members=2, day="Wkday", seed=23)
        text = encode(hh, codec)
        decoded = decode(text, codec)
        assert households_equal(hh, decoded, codec)
        comp = text.split("\n", 1)[1]
        print(
            f"[OK] codec={codec:<18s} K={hh['K']} chars={len(text):4d} "
            f"lines={len(comp.splitlines())}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
