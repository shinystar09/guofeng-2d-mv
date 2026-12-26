"""Decode every video frame and audio packet. A review aid, not a verdict on acting."""

import argparse
import json
from fractions import Fraction
from pathlib import Path

import av
import numpy as np
from PIL import Image, ImageDraw
from plan import file_hash, load_plan


def audit(path, plan=None, view=None, mute=False, board=None, roi=None):
    path = Path(path)
    err = []
    notes = []
    if plan:
        m, _ = load_plan(plan)
    with av.open(str(path)) as movie:
        v = movie.streams.video[0]
        if v.average_rate is None:
            raise ValueError("No usable frame rate")
        rate = Fraction(v.average_rate)
        codec = v.codec_context
        codec.thread_count = 2
        w, h = codec.width, codec.height
        total = v.frames
        if plan:
            if list((w, h)) != m["views"][view or next(iter(m["views"]))]:
                err.append("size")
            if rate != m["fps"]:
                err.append("fps")
            total = m["frames"]
        if roi:
            x, y, x1, y1 = roi
            if not 0 <= x < x1 <= w or not 0 <= y < y1 <= h:
                raise ValueError("ROI outside video")
        selected = set([0, max(0, total - 1)])
        if plan:
            selected.update(k["frame"] for k in m.get("marks", []))
        if total:
            selected.update(map(int, np.linspace(0, total - 1, 8)))
        selected = sorted(selected)
        cols = 4 if w >= h else 6
        bw = 392 if w >= h else 211
        bh = round(bw * h / w)
        if board:
            index = Image.new(
                "RGB", (bw * cols, (bh + 25) * ((len(selected) + cols - 1) // cols)), (18, 20, 26)
            )
            pen = ImageDraw.Draw(index)
        last = None
        diffs = []
        luma = []
        black = []
        repeat = []
        pts = 0
        count = 0
        regions = []
        for j, f in enumerate(movie.decode(v)):
            count += 1
            if f.pts is None or abs(f.pts * f.time_base - j / rate) > Fraction(1, 50000):
                pts += 1
            # Use decoded luma in full resolution, with line padding excluded.
            if f.format.name in ("yuv420p", "yuv444p", "yuv422p"):
                pl = f.planes[0]
                y8 = np.frombuffer(pl, dtype=np.uint8, count=pl.line_size * h).reshape(
                    h, pl.line_size
                )[:, :w]
            else:
                y8 = f.to_ndarray(format="gray")
            luma.append(float(y8[::4, ::4].mean()))
            if luma[-1] <= 21 and np.percentile(y8[::4, ::4], 98) < 27:
                black.append(j)
            if last is not None:
                if np.array_equal(last, y8):
                    repeat.append(j)
                diffs.append(float(np.abs(y8[::3, ::3].astype("i2") - last[::3, ::3]).mean()))
                if roi:
                    reg = np.s_[y:y1:2, x:x1:2]
                    regions.append(float(np.abs(y8[reg].astype("i2") - last[reg]).mean()))
            last = y8.copy()
            if board and j in selected:
                ix = selected.index(j)
                dx, dy = ix % cols * bw, ix // cols * (bh + 25)
                index.paste(f.to_image().resize((bw, bh), Image.Resampling.LANCZOS), (dx, dy))
                pen.text(
                    (dx + 8, dy + bh + 4), f"F {j:04d}   {float(j / rate):.3f}s", fill="#fedca0"
                )
        if board:
            index.save(board, quality=94)
        if not count:
            raise ValueError("No decoded frame")
        if total and total != count:
            err.append(f"frames {total} != {count}")
        if pts:
            err.append("pts")
        if repeat:
            notes.append("Review holds or duplicate frames")
        if black:
            notes.append("Review dark frames")
        duration = float(count / rate)

        def stats(a):
            if not a:
                return None
            return dict(
                percentiles_0_50_95_100=np.percentile(a, [0, 50, 95, 100]).round(4).tolist(),
                fastest_arrivals=(np.argsort(a)[-8:][::-1] + 1).tolist(),
            )

        r = dict(
            file=path.name,
            sha256=file_hash(path),
            size=[w, h],
            fps=str(rate),
            codec=codec.name,
            frames=count,
            seconds=duration,
            irregular_pts=pts,
            duplicate_luma=repeat,
            black=black,
            luma_delta=stats(diffs),
            roi=roi,
            roi_delta=stats(regions),
            reviewed_at=selected if board else None,
        )
    with av.open(str(path)) as a:
        need = bool(plan and m.get("tracks") and not mute)
        if not a.streams.audio:
            if need:
                err.append("missing audio")
            r["audio"] = None
        else:
            if mute:
                err.append("unexpected audio")
            track = a.streams.audio[0]
            if track.start_time and abs(float(track.start_time * track.time_base)) > 1 / float(
                rate
            ):
                err.append("audio start")
            peak = 0.0
            n = 0
            energy = 0.0
            for f in a.decode(track):
                data = f.to_ndarray()
                if np.issubdtype(data.dtype, np.integer):
                    data = data.astype("f4") / (np.iinfo(data.dtype).max + 1)
                peak = max(peak, float(np.max(np.abs(data))))
                n += f.samples
                energy += float((data * data).sum()) / len(f.layout.channels)
            sample_rate = track.codec_context.sample_rate
            sec = n / sample_rate
            if not n or peak < 1.0e-5:
                err.append("silence")
            if peak >= 1:
                notes.append("Audio sample overload")
            if abs(sec - duration) > max(1 / float(rate), 1024 / sample_rate) + 0.001:
                err.append("audio sync")
            r["audio"] = dict(
                codec=track.codec_context.name,
                rate=sample_rate,
                seconds=round(sec, 6),
                peak=round(peak, 4),
                rms_dbfs=round(float(10 * np.log10(max(energy / max(1, n), 1.0e-12))), 3),
            )
    r.update(errors=err, warnings=notes)
    return r


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("video", type=Path)
    p.add_argument("--plan")
    p.add_argument("--view")
    p.add_argument("--mute", action="store_true")
    p.add_argument("--board")
    p.add_argument("--roi", nargs=4, type=int)
    p.add_argument("--report")
    a = p.parse_args()
    for dest in [a.report, a.board]:
        if dest and Path(dest).resolve() == a.video.resolve():
            raise ValueError("Output conflicts with video")
    result = audit(a.video, a.plan, a.view, a.mute, a.board, a.roi)
    s = json.dumps(result, ensure_ascii=False, indent=2)
    if a.report:
        Path(a.report).write_text(s, encoding="utf8")
    print(json.dumps(result, ensure_ascii=False))
    if result["errors"]:
        raise SystemExit(1)
