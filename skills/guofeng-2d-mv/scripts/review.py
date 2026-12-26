"""Create a local offline frame-review page from a data file and adjacent MP4s."""

import argparse
import base64
import io
import json
from fractions import Fraction
from html import escape
from pathlib import Path
from urllib.parse import quote

import av
import numpy as np
from PIL import Image


def thumbnail(frame, target, box=None):
    im = frame.to_image()
    if box:
        x, y, r, b = box
        if not 0 <= x < r <= im.width or not 0 <= y < b <= im.height:
            raise ValueError(f"Invalid crop at {box}")
        im = im.crop(box)
    im.thumbnail(target, Image.Resampling.LANCZOS)
    stream = io.BytesIO()
    im.save(stream, format="JPEG", quality=91 if target[0] > 500 else 85, optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(stream.getvalue()).decode("ascii")


def build(recipe, output, replace=False):
    output = Path(output).resolve()
    if output.suffix.lower() != ".html" or output == Path(recipe).resolve():
        raise ValueError("Use a separate .html output")
    if output.is_file() and not replace:
        raise FileExistsError(output)
    cfg = json.loads(Path(recipe).read_text(encoding="utf-8-sig"))
    items = cfg["versions"]
    if not 1 <= len(items) <= 5:
        raise ValueError("Supply 1 to 5 versions")
    data = {"title": str(cfg["title"]), "loop": cfg.get("loop"), "entries": [], "fps": None}
    for rec in items:
        f = (output.parent / rec["file"]).resolve()
        if f.parent != output.parent or f.suffix.lower() != ".mp4" or not f.is_file():
            raise ValueError("Review page and local MP4s must share a directory")
        with av.open(str(f)) as clip:
            v = clip.streams.video[0]
            codec = v.codec_context
            codec.thread_count = 2
            fps = Fraction(v.average_rate)
            if fps.denominator != 1 or (data["fps"] and fps != data["fps"]):
                raise ValueError("Use a single integer fps")
            fps = data["fps"] = int(fps)
            width, height = codec.width, codec.height
            portrait = height > width
            n = v.frames
            if n < 2:
                raise ValueError("Need at least 2 indexed video frames")
            poster = rec.get("poster", int(n * 0.45))
            points = rec.get("marks") or [
                [int(t), str(i + 1)]
                for i, t in enumerate(np.unique(np.linspace(0, n - 1, 6, dtype=int)))
            ]
            chosen = [point[0] for point in points]
            if any(
                type(k) != int or k < 0 or k >= n for k in [*chosen, poster]
            ) or chosen != sorted(set(chosen)):
                raise ValueError("Provide unique, ascending frame indices")
            loop = data.get("loop")
            if loop and not (type(loop[0]) == type(loop[1]) == int and 0 <= loop[0] < loop[1] <= n):
                raise ValueError("Invalid loop span")
            entry = dict(
                name=str(rec["name"]),
                url=quote(f.name),
                size=[width, height],
                n=n,
                sound=bool(clip.streams.audio),
                marks=[],
                portrait=portrait,
            )
            for i, frame in enumerate(clip.decode(v)):
                if i == poster:
                    entry["poster"] = thumbnail(frame, (700, 1340) if portrait else (1520, 855))
                if i in chosen:
                    point = points[chosen.index(i)]
                    entry["marks"].append(
                        [
                            i,
                            str(point[1]),
                            thumbnail(frame, (232, 295), point[2] if len(point) > 2 else None),
                        ]
                    )
                if i == max(*chosen, poster):
                    break
            if len(entry["marks"]) != len(points) or "poster" not in entry:
                raise ValueError("Incomplete file")
            data["entries"].append(entry)
    js = json.dumps(data, ensure_ascii=True, separators=(",", ":")).replace("<", r"\u003c")
    template = Path(__file__).with_name("review.html").read_text(encoding="utf8")
    before, token, after = template.partition("__DATA__")
    if not token:
        raise ValueError("Review template missing data marker")
    page = before.replace("__TITLE__", escape(data["title"])) + js + after
    output.write_text(page, encoding="utf8")
    print(f"{output.name}   {len(items)} versions   {data['fps']} fps")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("config")
    p.add_argument("html")
    p.add_argument("--replace", action="store_true")
    a = p.parse_args()
    build(a.config, a.html, a.replace)
