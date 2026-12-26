"""Bind ready local animation rigs and PNGs to an integer-frame edit list. No downloads."""

import argparse
import json
from pathlib import Path

from PIL import Image
from plan import file_hash, load_plan


def assemble(root, recipe):
    fps = recipe.get("fps", 60)
    data = dict(
        version=1,
        fps=fps,
        views=recipe["views"],
        assets={},
        shots=[],
        tracks=recipe.get("tracks", []),
        marks=recipe.get("marks", []),
    )
    for name, spec in recipe["assets"].items():
        p = (root / spec["path"]).resolve()
        if not p.is_file() or not p.is_relative_to(root):
            raise ValueError(f"Cannot resolve asset {name}")
        rec = dict(spec, sha256=file_hash(p))
        if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".bmp"):
            with Image.open(p) as im:
                rec["size"] = list(im.size)
        data["assets"][name] = rec
    start = 0
    for i, segment in enumerate(recipe["shots"]):
        key = segment["rig"]
        rig = json.loads((root / data["assets"][key]["path"]).read_text(encoding="utf-8-sig"))
        missing = set(data["views"]) - set(rig["views"])
        if missing:
            raise ValueError(f"Missing views {missing}")
        images = set()
        for layer in rig["layers"]:
            for v in data["views"]:
                piece = {**layer, **layer.get("views", {}).get(v, {})}
                images.add(piece["asset"])
                images.update(c[1] for c in piece.get("cels", []))
        if "rig" in images or key in images:
            raise ValueError("Rig cannot also be an image asset")
        stop = start + round(float(rig["duration"]) * fps)
        data["shots"].append(
            dict(
                id=segment.get("id", f"s{1 + i:02}"),
                start=start,
                stop=stop,
                renderer="layers",
                uses=[key, *sorted(images)],
                bindings={"rig": key},
                action=segment["action"],
                shutter=segment.get("shutter", 0.35),
            )
        )
        start = stop
    return data


def build(recipe, destination):
    path = Path(recipe).resolve()
    dest = Path(destination).resolve()
    if dest.parent != path.parent or dest.suffix.lower() != ".json":
        raise ValueError("Write the plan beside the input JSON")
    r = json.loads(path.read_text(encoding="utf-8-sig"))
    p = assemble(path.parent, r)
    with dest.open("x", encoding="utf8") as handle:
        json.dump(p, handle, ensure_ascii=False, indent=2)
    try:
        load_plan(dest)
    except Exception:
        dest.unlink()
        raise
    return p["shots"][-1]["stop"]


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("recipe", type=Path)
    a.add_argument("output", type=Path)
    args = a.parse_args()
    print(build(args.recipe, args.output), "frames")
