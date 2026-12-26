"""Measure edge stretch and front-facing folds of a specific skinned layer before and after correction."""

import argparse
import json
from pathlib import Path

import numpy as np
from layers import Rigidity, compile_arms, evaluate, skin
from PIL import Image
from plan import load_plan


def compare(plan, layer_id, rig_key="rig"):
    config, assets = load_plan(plan)
    rig = json.loads(assets[rig_key].read_text(encoding="utf-8-sig"))
    sp = next(s for s in rig["layers"] if s["id"] == layer_id)
    if not sp.get("stiffness_px", 0) > 0 or not sp.get("bones"):
        raise ValueError("Requires a skinned layer with stiffness_px > 0")
    if sp.get("cels"):
        raise ValueError("Test each cel at its native bounds separately")
    nx, ny = sp.get("grid", [105, 73])
    with Image.open(assets[sp["asset"]]) as im:
        dims = sp.get("dimensions", im.size)
        a = np.asarray(im.convert("RGBA").getchannel("A").resize((nx, ny)))
    valid = a >= 160
    vertices, _, joints = skin(sp, dims, rig["duration"])
    chains = compile_arms(sp, joints, rig["duration"])
    worst = 0.0
    p = vertices[:, :3].copy().reshape(ny, nx, 3)
    matrices = np.repeat(np.eye(4)[None], 32, axis=0)
    engine = Rigidity(vertices, nx, ny, len(joints), sp["stiffness_px"])
    rx = np.linalg.norm(np.diff(p, axis=1), axis=2)
    ry = np.linalg.norm(np.diff(p, axis=0), axis=2)
    maskx = valid[:, 1:] & valid[:, :-1]
    masky = valid[1:] & valid[:-1]

    def measure(xyz):
        pts = xyz.reshape(ny, nx, 3)
        u = np.diff(pts, axis=1)
        v = np.diff(pts, axis=0)
        flat = np.concatenate(
            [(np.linalg.norm(u, axis=2) / rx)[maskx], (np.linalg.norm(v, axis=2) / ry)[masky]]
        )

        def area(s, t):
            return s[:, :, 0] * t[:, :, 1] - s[:, :, 1] * t[:, :, 0]

        face_a = (area(u[:-1], v[:, :-1]) <= 0) & maskx[:-1] & masky[:, :-1]
        face_b = (area(u[1:], v[:, 1:]) <= 0) & maskx[1:] & masky[:, 1:]
        return [flat.min(), flat.max(), np.mean(abs(flat - 1)), face_a.sum() + face_b.sum()]

    fps = config["fps"]
    stats = []
    for j in range(round(rig["duration"] * fps)):
        t = j / fps
        worst = max(worst, evaluate(matrices, joints, chains, t))
        field = np.einsum(
            "ijk,kmn->ijmn", engine.w, matrices[: len(joints), :3].astype("f4"), optimize=False
        )
        before = np.einsum("...ij,...j->...i", field[:, :, :, :3], p) + field[:, :, :, 3]
        stats.append([measure(before), measure(engine.solve(matrices)[:, :3])])
    out = {
        "layer": layer_id,
        "frames": len(stats),
        "bones": len(joints) - 1,
        "space": "local XYZ lengths and local XY orientation, alpha >= 160 at mesh samples",
    }
    for name, table in zip(
        ["linear", "constrained"], np.array(stats).transpose(1, 0, 2), strict=True
    ):
        out[name] = dict(
            min_ratio=round(float(table[:, 0].min()), 4),
            max_ratio=round(float(table[:, 1].max()), 4),
            mean_abs_ratio_error=round(float(table[:, 2].mean()), 5),
            frames_with_flipped_triangles=int((table[:, 3] > 0).sum()),
            max_flips=int(table[:, 3].max()),
        )
    if chains:
        out["ik"] = {"chains": len(chains), "max_clamp_px": round(worst, 6)}
    return out


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("plan")
    a.add_argument("layer")
    a.add_argument("--rig", default="rig")
    a.add_argument("--report")
    args = a.parse_args()
    text = json.dumps(compare(args.plan, args.layer, args.rig), ensure_ascii=False, indent=2)
    if args.report:
        Path(args.report).write_text(text, encoding="utf8")
    print(text)
