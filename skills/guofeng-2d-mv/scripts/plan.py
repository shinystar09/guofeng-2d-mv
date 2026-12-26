"""Plan validation, local asset bindings, and cue analysis for original MV projects."""

import argparse
import json
from hashlib import sha256
from pathlib import Path

import numpy as np
from PIL import Image


def file_hash(path):
    with path.open("rb") as f:
        h = sha256()
        for b in iter(lambda: f.read(1 << 19), b""):
            h.update(b)
        return h.hexdigest()


def load_plan(path, check=True):
    p = Path(path).resolve()
    m = json.loads(p.read_text(encoding="utf-8-sig"))
    if m.get("version") != 1:
        raise ValueError("Unknown plan version")
    fps = m["fps"]
    if type(fps) != int or fps <= 0 or fps > 240:
        raise ValueError("fps must be an integer in 1..240")
    if not m["views"]:
        raise ValueError("Missing views")
    for name, size in m["views"].items():
        if len(size) != 2 or any(type(x) != int or x <= 0 or x % 2 for x in size):
            raise ValueError(f"{name}: need two positive even dimensions")
    bound = {}
    for name, v in m["assets"].items():
        if not name or not v.get("path") or not v.get("source"):
            raise ValueError(f"{name}: missing path or source")
        if Path(v["path"]).is_absolute():
            raise ValueError(f"{name}: use a relative asset path")
        file = (p.parent / v["path"]).resolve()
        if not file.is_file() or not file.is_relative_to(p.parent):
            raise ValueError(f"{name}: missing or external asset")
        if check and v.get("sha256") and file_hash(file) != v["sha256"]:
            raise ValueError(f"{name}: changed asset")
        if v.get("alpha") or v.get("size"):
            with Image.open(file) as im:
                if v.get("size") and list(im.size) != v["size"]:
                    raise ValueError(f"{name}: wrong dimensions")
                if v.get("alpha"):
                    if "A" not in im.getbands():
                        raise ValueError(f"{name}: missing alpha")
                    lo, hi = im.getchannel("A").getextrema()
                    if lo > 12 or hi < 80:
                        raise ValueError(f"{name}: missing transparent or visible region")
        bound[name] = file
    seen = set()
    frame = 0
    for sh in m["shots"]:
        if not sh.get("id") or sh["id"] in seen:
            raise ValueError("Missing or duplicate shot ID")
        seen.add(sh["id"])
        if (
            not sh["renderer"]
            or type(sh["start"]) != int
            or sh["start"] != frame
            or type(sh["stop"]) != int
            or sh["stop"] <= frame
        ):
            raise ValueError(f"Gap/overlap or invalid range at {sh['id']}")
        if not sh.get("action"):
            raise ValueError(f"{sh['id']}: specify the performance beat")
        if len(sh["uses"]) != len(set(sh["uses"])) or not set(sh["uses"]) <= set(bound):
            raise ValueError(f"{sh['id']}: unresolved or duplicate asset reference")
        for alias, original in sh.get("bindings", {}).items():
            if (
                not alias
                or original not in sh["uses"]
                or (alias in sh["uses"] and alias != original)
            ):
                raise ValueError(f"Invalid binding {alias}")
        if not 0 <= sh.get("shutter", 0.35) <= 1:
            raise ValueError("Shutter fraction must be in 0..1")
        frame = sh["stop"]
    if not seen:
        raise ValueError("Empty timeline")
    for a in m.get("tracks", []):
        if (
            a["asset"] not in bound
            or not 0 <= a["start"] < a["stop"] <= frame
            or a.get("in", 0) < 0
        ):
            raise ValueError(f"Invalid audio cue {a}")
        if not all(type(a[k]) == int for k in ("start", "stop")):
            raise ValueError("Integer frame index required")
        if not 0 <= a.get("gain", 1) <= 8:
            raise ValueError("Invalid audio gain")
        if not 0 <= a.get("fade", 0) <= (a["stop"] - a["start"]) / (2 * fps):
            raise ValueError("Invalid fade length")
    for cue in m.get("marks", []):
        if type(cue["frame"]) != int or not 0 <= cue["frame"] < frame:
            raise ValueError(f"Mark beyond timeline {cue}")
    m["frames"] = frame
    return m, bound


def rebind(source, destination, names):
    """Renew only explicitly named fingerprints after the artist reviews the change."""
    source = Path(source).resolve()
    destination = Path(destination).resolve()
    if destination.suffix.lower() != ".json" or destination.parent != source.parent:
        raise ValueError("New plan must be a sibling JSON file")
    data, files = load_plan(source, check=False)
    data.pop("frames", None)
    allow = set(names)
    if not allow or allow - set(files):
        raise ValueError("Select existing asset IDs with --accept")
    for key, path in files.items():
        digest = file_hash(path)
        if key in allow:
            data["assets"][key]["sha256"] = digest
        elif data["assets"][key].get("sha256", digest) != digest:
            raise ValueError(f"Unreviewed change: {key}")
    with destination.open("x", encoding="utf8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
    try:
        load_plan(destination)
    except Exception:
        destination.unlink()
        raise
    return dict(plan=destination.name, accepted=sorted(allow))


def sheet(path, nx, ny, trim=0, gap=0):
    """Return UV rectangles; no alteration of key art. Odd pixel remainders go to nearest border."""
    if min(nx, ny) < 1 or min(trim, gap) < 0:
        raise ValueError("Grid geometry")
    with Image.open(path) as im:
        w, h = im.size
        sx = (w - 2 * trim - (nx - 1) * gap) / nx
        sy = (h - 2 * trim - (ny - 1) * gap) / ny
        if min(sx, sy) < 1:
            raise ValueError("No pixels left")
        for j in range(ny):
            for i in range(nx):
                rect = (
                    trim + round(sx * i) + gap * i,
                    trim + round(sy * j) + gap * j,
                    trim + round(sx * (i + 1)) + gap * i,
                    trim + round(sy * (j + 1)) + gap * j,
                )
                cell = im.crop(rect)
                if "A" in cell.getbands() and cell.getchannel("A").getextrema()[1] == 0:
                    raise ValueError(f"Empty cell {i},{j}")
                yield [*rect]


def cue_peaks(path, fps):
    """Log-spaced band rise with local median subtraction. Reports candidates only."""
    if type(fps) != int or not 1 <= fps <= 240:
        raise ValueError("Choose integer FPS 1–240")
    import soundfile as sf
    from scipy.ndimage import median_filter
    from scipy.signal import find_peaks

    y, r = sf.read(path, always_2d=True, dtype="float32")
    y = y.mean(1)
    n = round(r * 0.045)
    if len(y) < n * 2:
        return []
    hop = round(r * 0.008)
    bins = np.fft.rfftfreq(n, 1 / r)
    limits = np.geomspace(42.0, min(12500.0, r * 0.49), 19)
    band = np.array(
        [(bins >= a) & (bins < b) for a, b in zip(limits[:-1], limits[1:], strict=True)], dtype="f4"
    )
    win = np.hanning(n).astype("f4")
    blocks = np.lib.stride_tricks.sliding_window_view(y, n)[::hop]
    levels = []
    for i in range(0, len(blocks), 512):
        e = np.abs(np.fft.rfft(blocks[i : i + 512] * win)) ** 2
        levels.append(np.log(1.0 + e @ band.T))
    a = np.vstack(levels)
    v = np.maximum(a[2:] - a[:-2], 0.0).mean(axis=1)
    v = np.maximum(v - median_filter(v, 65), 0.0)
    if np.max(v) < 0.001:
        return []
    p, _ = find_peaks(
        v, distance=max(1, round(0.11 * r / hop)), prominence=max(0.02, np.quantile(v, 0.84))
    )
    return [
        dict(
            frame=round(((int(j) + 1) * hop + n / 2) / r * fps),
            strength=round(float(v[j] / v.max()), 4),
        )
        for j in p
    ]


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("file", type=Path)
    group = p.add_mutually_exclusive_group()
    group.add_argument("--sheet", nargs=2, type=int, metavar=("COLS", "ROWS"))
    group.add_argument("--peaks", type=int, metavar="FPS")
    group.add_argument("--rebind", type=Path, metavar="NEW_PLAN")
    p.add_argument("--accept", nargs="+", default=[])
    p.add_argument("--trim", type=int, default=0)
    p.add_argument("--gap", type=int, default=0)
    a = p.parse_args()
    if a.accept and not a.rebind:
        p.error("--accept requires --rebind")
    if a.rebind:
        r = rebind(a.file, a.rebind, a.accept)
    elif a.sheet:
        r = list(sheet(a.file, *a.sheet, a.trim, a.gap))
    elif a.peaks:
        r = cue_peaks(a.file, a.peaks)
    else:
        m, b = load_plan(a.file)
        r = dict(
            frames=m["frames"],
            seconds=m["frames"] / m["fps"],
            assets=list(b),
            shots=[s["id"] for s in m["shots"]],
        )
    print(json.dumps(r, ensure_ascii=False))
