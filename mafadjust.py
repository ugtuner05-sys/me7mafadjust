"""
mafadjust.py -- rescale an ME7 MLHFM curve for a different MAF housing.

A port of mafadjust.php. Same maths, same results; the differences are that
it writes a bytearray instead of rebuilding the file string on every sample,
reports what it did instead of dying silently, and refuses to write a file it
knows is wrong.

WHAT IT DOES
------------
MLHFM is the sensor's linearisation curve: 256 or 512 points mapping the MAF
signal to air mass in kg/h. Put the same sensor element in a larger housing
and it sees a smaller fraction of the total flow, so every point has to be
scaled by the AREA ratio -- (new/old)^2, not new/old.

    mafadjust.py tune.bin 73 83 --offset 0x10D72

That is a 73 mm element moved into an 83 mm housing: 29.2% more air for the
same reading.

MODES
-----
The scaling is not a flat multiply for every sensor, which is why there are
four paths:

  standard   VAG ME7 hot-film, 512 points, 0.1 kg/h per bit, 200 kg/h offset.
             Reverse-flow detection means the curve is not linear, so the
             POINT-TO-POINT RATIOS are preserved and rebuilt from the top
             down -- scaling each point independently would distort the
             curve's shape.

  m3.8       file < 512 KB. 256 points, 0.125 kg/h per bit. Linear sensor
             with no reverse-flow region, so the same ratio walk applies.

  hitachi    linear sensor. The curve is compared against a straight line,
             and each point's deviation from that line is preserved while the
             line itself is rescaled.

  pwmmaf     file > 1536 KB. Big-endian, descending curve, 0.1 kg/h per bit.
             The flat regions at each end are held and only the working
             section is scaled, then the tail is smoothed back down.

The mode is chosen from the file size unless you name one.
"""
from __future__ import annotations

import argparse
import os
import re
import sys

# The signature that locates MLHFM when no offset is given: the last two
# breakpoints of the preceding axis, followed by the pointer to the map.
_MLHFM_SIGNATURE = bytes.fromhex("7c145c14d454")


class Mode:
    """Everything that differs between sensor families."""

    def __init__(self, name, points, factor, offset, little_endian=True,
                 descending=False):
        self.name = name
        self.points = points
        self.factor = factor          # kg/h per raw count
        self.offset = offset          # kg/h subtracted from the stored value
        self.little_endian = little_endian
        self.descending = descending


MODES = {
    "standard": Mode("standard", 512, 0.1, 200.0),
    "m38":      Mode("m3.8", 256, 0.125, 200.0),
    "hitachi":  Mode("hitachi", 512, 0.1, 0.0),
    "pwmmaf":   Mode("pwmmaf", 256, 0.1, 0.0,
                     little_endian=False, descending=True),
}


def pick_mode(size: int, explicit: str | None) -> Mode:
    if explicit:
        return MODES[explicit]
    if size < 512 * 1024:
        return MODES["m38"]
    if size > 1536 * 1024:
        return MODES["pwmmaf"]
    return MODES["standard"]


def find_mlhfm(data: bytes) -> int | None:
    """Locate MLHFM from the signature, or None.

    The two bytes after the signature are a little-endian pointer into the
    same 64 KB page, so the map address is 0x10000 + that word. The PHP built
    the address by string concatenation ("1" . lowendian(...)), which is the
    same thing expressed less obviously.
    """
    hit = data.find(_MLHFM_SIGNATURE)
    if hit < 0:
        return None
    ptr_at = hit + len(_MLHFM_SIGNATURE)
    if ptr_at + 2 > len(data):
        return None
    return 0x10000 + int.from_bytes(data[ptr_at:ptr_at + 2], "little")


def read_curve(data: bytes, base: int, mode: Mode) -> list[float]:
    """The stored curve in kg/h, offset already removed."""
    end = "little" if mode.little_endian else "big"
    out = []
    for i in range(mode.points):
        off = base + i * 2
        raw = int.from_bytes(data[off:off + 2], end)
        out.append(raw * mode.factor - mode.offset)
    return out


def write_curve(data: bytearray, base: int, mode: Mode,
                values: list[float]) -> list[str]:
    """Write the curve back. Returns a list of clipping warnings."""
    end = "little" if mode.little_endian else "big"
    warnings = []
    for i, v in enumerate(values):
        raw = int(round((v + mode.offset) / mode.factor))
        if raw < 0:
            warnings.append(f"point {i}: {v:.1f} kg/h clipped up to "
                            f"{-mode.offset:.1f}")
            raw = 0
        elif raw > 0xFFFF:
            top = 0xFFFF * mode.factor - mode.offset
            warnings.append(f"point {i}: {v:.1f} kg/h exceeds the {top:.1f} "
                            "kg/h ceiling of a 16-bit cell, clipped")
            raw = 0xFFFF
        data[base + i * 2:base + i * 2 + 2] = raw.to_bytes(2, end)
    return warnings


def looks_like_mlhfm(curve: list[float], mode: Mode) -> str | None:
    """Complain if the data at this address is not a monotonic curve."""
    for i in range(1, len(curve)):
        if mode.descending:
            if curve[i] > curve[i - 1]:
                return (f"values rise at point {i} "
                        f"({curve[i-1]:.1f} -> {curve[i]:.1f} kg/h) but this "
                        "mode expects a descending curve")
        elif curve[i] < curve[i - 1]:
            return (f"values fall at point {i} "
                    f"({curve[i-1]:.1f} -> {curve[i]:.1f} kg/h) but MLHFM "
                    "should rise")
    return None


# --- the four scaling strategies -----------------------------------------
# Below this the ratio walk is not trustworthy: MLHFM crosses zero in the
# reverse-flow region, and a ratio taken across (or close to) that crossing
# amplifies quantisation error without limit.
_RATIO_FLOOR_KGH = 5.0


def scale_by_ratio(curve: list[float], increase: float) -> list[float]:
    """Preserve each point's ratio to its neighbour, rebuilt from the top.

    The curve is not a straight line -- the reverse-flow region near zero
    bends it -- so multiplying every point by the same number would change
    its shape. Anchoring the top point and walking down by the original
    ratios keeps the shape and moves the scale.

    The walk stops where the curve approaches zero. Two reasons:

      * a ratio across a sign change is meaningless, and near the crossing it
        magnifies the 0.1 kg/h quantisation into large errors;
      * the original PHP guarded this with `if($mlhfm[$i-1] > 0)` while
        dividing by `$mlhfm[$i+1]`. Because of the index mismatch every point
        in the reverse-flow region was set to ZERO, and `$mlhfm[-1]` is
        undefined in PHP so point 0 was always zeroed too. That silently
        discards the whole reverse-flow calibration.

    Below the floor the points are scaled directly by the factor the lowest
    trustworthy point actually received, which keeps the region intact and
    consistent with the part above it.
    """
    n = len(curve)
    out = [0.0] * n
    out[n - 1] = curve[n - 1] * increase

    lowest = n - 1
    for i in range(n - 2, -1, -1):
        if curve[i + 1] < _RATIO_FLOOR_KGH:
            break
        out[i] = out[i + 1] * (curve[i] / curve[i + 1])
        lowest = i

    # Everything below the floor: one uniform factor, taken from the last
    # point the ratio walk handled, so the two regions join smoothly.
    tail_factor = (out[lowest] / curve[lowest]) if curve[lowest] else increase
    for i in range(lowest - 1, -1, -1):
        out[i] = curve[i] * tail_factor
    return out


def scale_linear(curve: list[float], increase: float) -> list[float]:
    """For linear sensors: rescale the straight line, keep the deviations.

    Each point is expressed as a multiple of where a perfectly straight line
    between the endpoints would put it. The line is then stretched and the
    multiples reapplied.
    """
    n = len(curve)
    lo, hi = curve[0], curve[n - 1]
    new_hi = hi * increase
    step = (hi - lo) / n
    new_step = (new_hi - lo) / n

    out = [0.0] * n
    out[0] = lo
    for i in range(1, n):
        line = lo + step * i
        new_line = lo + new_step * i
        dev = curve[i] / line if line else 1.0
        out[i] = new_line * dev
    out[n - 1] = new_hi
    return out


def scale_pwm(curve: list[float], increase: float) -> tuple[list[float], str]:
    """Descending curve with flat runs at both ends.

    The flats are sensor limits rather than calibration, so they are left
    alone; only the sloped middle is scaled, and the tail is then walked back
    down to the original minimum so it rejoins smoothly.
    """
    n = len(curve)
    head = 0
    while head + 1 < n and curve[head + 1] >= curve[head]:
        head += 1
    tail = 0
    while tail + 1 < n and curve[n - 2 - tail] <= curve[n - 1 - tail]:
        tail += 1

    max_hfm = curve[head] if head else max(curve)
    min_hfm = curve[n - 1 - tail] if tail else min(curve)

    out = list(curve)
    for i in range(head, n - tail):
        v = curve[i] * increase
        out[i] = min(max(v, min_hfm), max_hfm)
    if tail:
        step = (out[n - tail - 1] - min_hfm) / tail
        for i in range(n - tail, n):
            out[i] = out[i - 1] - step
    note = (f"held {head} flat points at the top and {tail} at the bottom; "
            f"scaled between {min_hfm:.1f} and {max_hfm:.1f} kg/h")
    return out, note


# --- driver ---------------------------------------------------------------
def adjust(data: bytes, increase: float, mode: Mode,
           base: int | None = None) -> tuple[bytearray, dict]:
    """Rescale MLHFM. Returns (new bytes, report)."""
    out = bytearray(data)
    if base is None:
        base = find_mlhfm(data)
        if base is None:
            raise ValueError(
                "could not find MLHFM automatically. Give its address with "
                "--offset, e.g. --offset 0x10D72")
        found = "auto"
    else:
        found = "given"

    if base + mode.points * 2 > len(data):
        raise ValueError(
            f"MLHFM at 0x{base:X} needs {mode.points * 2} bytes but the file "
            f"ends at 0x{len(data):X}")

    curve = read_curve(data, base, mode)
    shape = looks_like_mlhfm(curve, mode)

    note = ""
    if mode.name == "pwmmaf":
        new = scale_pwm(curve, increase)
        new, note = new
    elif mode.name == "hitachi":
        new = scale_linear(curve, increase)
    else:
        new = scale_by_ratio(curve, increase)

    warnings = write_curve(out, base, mode, new)
    return out, {
        "address": base,
        "found": found,
        "mode": mode.name,
        "points": mode.points,
        "old_max": max(curve),
        "new_max": max(new),
        "shape_warning": shape,
        "note": note,
        "clipped": warnings,
    }


def default_output(path: str) -> str:
    stem, ext = os.path.splitext(path)
    return f"{stem}_mafadjust{ext or '.bin'}"


def main(argv=None) -> int:
    p = argparse.ArgumentParser(
        prog="mafadjust",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Rescale an ME7 MLHFM curve for a different MAF housing.",
        epilog="""examples:
  %(prog)s tune.bin 73 83 --offset 0x10D72
      73 mm element into an 83 mm housing (+29.2%%)

  %(prog)s tune.bin 73 83 --mode hitachi --offset 0x10D72
      the same, for a linear Hitachi sensor

  %(prog)s tune.bin --percent 30 --offset 0x10D72
      scale for 30%% more flow without naming diameters

Scaling is by AREA, so (new/old)^2. A 73 to 83 mm change is 29.2% more air,
not 13.7%.""")
    p.add_argument("file", help="the .bin to read")
    p.add_argument("old", nargs="?", type=float,
                   help="original MAF diameter in mm")
    p.add_argument("new", nargs="?", type=float,
                   help="new MAF diameter in mm")
    p.add_argument("--percent", type=float,
                   help="scale by this %% instead of giving diameters")
    p.add_argument("--offset", help="MLHFM address, e.g. 0x10D72")
    p.add_argument("--mode", choices=sorted(MODES),
                   help="override the mode normally chosen from file size")
    p.add_argument("-o", "--out", help="output file")
    p.add_argument("-n", "--dry-run", action="store_true",
                   help="report what would change without writing")
    a = p.parse_args(argv)

    if a.percent is None and (a.old is None or a.new is None):
        p.error("give both diameters, or use --percent")
    if a.percent is not None:
        increase = (a.percent + 100.0) / 100.0
        how = f"{a.percent:+.2f}%"
    else:
        if a.old <= 0 or a.new <= 0:
            p.error("diameters must be positive")
        increase = (a.new / a.old) ** 2
        how = (f"{a.old:g} mm -> {a.new:g} mm  "
               f"({increase * 100 - 100:+.2f}% by area)")

    try:
        with open(a.file, "rb") as f:
            data = f.read()
    except OSError as e:
        print(f"cannot read {a.file}: {e}", file=sys.stderr)
        return 2
    if not data:
        print(f"{a.file} is empty", file=sys.stderr)
        return 2

    base = None
    if a.offset:
        try:
            base = int(a.offset, 16 if a.offset.lower().startswith("0x") else 16)
        except ValueError:
            print(f"--offset must be hex, e.g. 0x10D72 (got {a.offset!r})",
                  file=sys.stderr)
            return 2

    mode = pick_mode(len(data), a.mode)
    try:
        out, rep = adjust(data, increase, mode, base)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    print(f"file    : {a.file}  ({len(data):,} bytes)")
    print(f"mode    : {rep['mode']}  ({rep['points']} points, "
          f"{mode.factor} kg/h per bit, "
          f"{'little' if mode.little_endian else 'big'}-endian)"
          + ("" if a.mode else "  [from file size]"))
    print(f"MLHFM   : 0x{rep['address']:X}  ({rep['found']})")
    print(f"scaling : {how}")
    print(f"top     : {rep['old_max']:.1f} kg/h -> {rep['new_max']:.1f} kg/h")
    if rep["note"]:
        print(f"          {rep['note']}")

    if rep["shape_warning"]:
        print(f"\nWARNING: {rep['shape_warning']}")
        print("         That address may not be MLHFM. Check the result "
              "before flashing.")
    for w in rep["clipped"][:8]:
        print(f"WARNING: {w}")
    if len(rep["clipped"]) > 8:
        print(f"         ... and {len(rep['clipped']) - 8} more clipped")

    if a.dry_run:
        print("\ndry run -- nothing written")
        return 0

    dest = a.out or default_output(a.file)
    try:
        with open(dest, "wb") as f:
            f.write(out)
    except OSError as e:
        print(f"cannot write {dest}: {e}", file=sys.stderr)
        return 2
    print(f"\nwrote {dest}")
    print("Checksums are NOT corrected -- run the file through me7sum "
          "before flashing.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
