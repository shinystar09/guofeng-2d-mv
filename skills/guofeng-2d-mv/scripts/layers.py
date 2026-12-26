"""Data-only layer animation, weighted bones, exposed cels, sorted painter's order. No script evaluation."""

import json
import sys
from pathlib import Path

import numpy as np
from film import cli
from motion import Keys, Lens, arm_ik, inertia, rot, unit
from stage import PROJECT, grid

V = """#version 330
//PROJECT
in vec3 rest;
in vec2 tex;
in vec4 weights,indices;
out vec2 uv;
out float shade;
uniform mat4 bones[32],model;
uniform vec4 rect;
void main(){
    vec4 skinned=vec4(0.);
    for(int k=0;k<4;k++){
        skinned+=weights[k]*(bones[int(indices[k])]*vec4(rest,1.));
    }
    vec4 pos=model*skinned;
    uv=rect.xy+tex*rect.zw;
    shade=clamp(1.+(skinned.z-rest.z)*.00095,.84,1.13);
    gl_Position=project(pos.xyz);
}""".replace("//PROJECT", PROJECT)

F = """#version 330
in vec2 uv;
in float shade;
uniform sampler2D tex0;
uniform vec4 tint;
uniform vec2 levels;
uniform float gain;
out vec4 color;
void main(){
    vec4 p=texture(tex0,uv);
    if(p.a<.003)discard;
    float a=clamp((p.a-levels.x)/(levels.y-levels.x),0.,1.)*tint.a;
    color=vec4(p.rgb/max(p.a,.008)*tint.rgb*shade*gain*a,a);
}"""


def transform(anchor, pose, scale=1.0):
    a = np.array(anchor, dtype=float)
    m = np.eye(4)
    m[:3, :3] = rot(*pose[3:]) * scale
    m[:3, 3] = a + pose[:3] - m[:3, :3] @ a
    return m


def anim(data, n, duration, follow=None, mode="limited"):
    arr = np.asarray(data, float)
    if not np.isfinite(arr).all():
        raise ValueError("Non-finite transform")
    if arr.shape == (n,):
        return lambda t: arr
    if arr.ndim != 2 or arr.shape[1] != n + 1:
        raise ValueError(f"Expected {n} values, or rows with time and {n} values")
    seq = Keys(arr, mode)
    if follow:
        seq = inertia(seq, duration, *follow)
    return lambda t: np.atleast_1d(seq(t))


def frame_at(direction, normal):
    x = unit(direction)
    y = unit(np.cross(normal, x))
    return np.column_stack((x, y, np.cross(x, y)))


class Arm:
    """Two rigid transforms in the parent bone's rest coordinates."""

    def __init__(self, shoulder, elbow, definition, duration):
        self.s = np.array(shoulder, float)
        self.e = np.array(elbow, float)
        self.w = np.array(definition["end"], float)
        pole = np.array(definition.get("rest_pole", elbow), float)
        if any(q.shape != (3,) or not np.isfinite(q).all() for q in (self.s, self.e, self.w, pole)):
            raise ValueError("IK needs finite 3D rest points")
        self.a = np.linalg.norm(self.e - self.s)
        self.b = np.linalg.norm(self.w - self.e)
        if min(self.a, self.b) < 1.0e-3:
            raise ValueError("Zero length IK bone")
        n = np.cross(self.w - self.s, pole - self.s)
        if np.linalg.norm(n) < 1.0e-8:
            raise ValueError("A straight bind pose needs rest_pole off the arm axis")
        self.upper = frame_at(self.e - self.s, n)
        self.lower = frame_at(self.w - self.e, n)
        mode = definition.get("mode", "limited")
        self.target = anim(definition["target"], 3, duration, mode=mode)
        self.pole = anim(definition["pole"], 3, duration, mode=mode)
        self.clamp = definition.get("clamp", False)
        self.label = definition["upper"] + "/" + definition["lower"]

    def eval(self, t):
        goal = self.target(t)
        pole = self.pole(t)
        try:
            e, w, err = arm_ik(self.s, goal, pole, self.a, self.b)
        except ValueError as ex:
            raise ValueError(
                f"{self.label} at {t:.5f}s: move pole off the IK axis and wrist away from shoulder"
            ) from ex
        if not self.clamp and err > 0.001:
            raise ValueError(
                f"{self.label} at {t:.5f}s: unreachable wrist by {err:.3f} pixels; revise target or use clamp"
            )
        n = np.cross(w - self.s, pole - self.s)

        def mat(direction, bind, origin, now):
            m = np.eye(4)
            m[:3, :3] = frame_at(direction, n) @ bind.T
            m[:3, 3] = now - m[:3, :3] @ origin
            return m

        return mat(e - self.s, self.upper, self.s, self.s), mat(w - e, self.lower, self.e, e), err


def compile_arms(spec, joints, duration):
    ix = {j[0]: i for i, j in enumerate(joints)}
    chains = {}
    used = set()
    for pair in spec.get("ik", []):
        a, b = ix.get(pair["upper"]), ix.get(pair["lower"])
        if not a or not b or joints[b][1] != a or a in used or b in used:
            raise ValueError("Use two unused parent-child bones for each IK chain")
        for k in (a, b):
            if any(field in spec["bones"][k - 1] for field in ("pose", "spring")):
                raise ValueError(f"IK controls {joints[k][0]}. Remove that bone's pose and spring.")
        chains[a] = (b, Arm(joints[a][2], joints[b][2], pair, duration))
        used.update((a, b))
    return chains


def evaluate(mats, joints, chains, t):
    solved = set()
    error = 0.0
    for i, (_name, parent, anchor, seq) in enumerate(joints):
        if i == 0 or i in solved:
            continue
        if i in chains:
            b, chain = chains[i]
            upper, lower, err = chain.eval(t)
            mats[i] = mats[parent] @ upper
            mats[b] = mats[parent] @ lower
            error = max(error, err)
            solved.add(b)
        else:
            mats[i] = mats[parent] @ transform(anchor, seq(t))
    return error


def skin(spec, texture_size, duration):
    tw, th = texture_size
    nx, ny = spec.get("grid", [105, 73] if spec.get("bones") else [2, 2])
    if not 2 <= nx <= 520 or not 2 <= ny <= 520:
        raise ValueError("Unsupported grid")
    uv = np.stack(np.meshgrid(np.linspace(0, 1, nx), np.linspace(0, 1, ny)), axis=-1)
    xy = (uv * [tw, th]).reshape(-1, 2)
    z = np.zeros(len(xy))
    joints = [("root", 0, None, None)]
    wi = [np.ones(len(xy))]
    ids = {"root": 0}
    for i, b in enumerate(spec.get("bones", []), 1):
        name = b["id"]
        if not name or "/" in name or i >= 32 or name in ids:
            raise ValueError("Duplicate or excessive bone")
        if b.get("parent", "root") not in ids:
            raise ValueError(f"Declare parent before child {name}")
        parent = ids[b.get("parent", "root")]
        ids[name] = i
        v = np.zeros(len(xy))
        for ellipse in b["zones"]:
            cx, cy, rx, ry, ang, strength = ellipse
            if min(rx, ry) <= 0 or strength < 0:
                raise ValueError("Invalid weighting ellipse")
            angles = rot(rz=ang)[:2, :2]
            q = ((xy - [cx, cy]) @ angles) / [rx, ry]
            v += strength * np.exp(-np.sum(q * q, axis=1) * 1.55)
        wi.append(v)
        joints.append(
            (
                name,
                parent,
                b["pivot"],
                anim(
                    b.get("pose", [0.0] * 6), 6, duration, b.get("spring"), b.get("mode", "limited")
                ),
            )
        )
    for cx, cy, rx, ry, depth in spec.get("relief", []):
        z += depth * np.exp(-np.sum(((xy - [cx, cy]) / [rx, ry]) ** 2, axis=1))
    while len(wi) < 4:
        wi.append(np.zeros(len(xy)))
    weights = np.stack(wi, axis=1)
    top = np.argpartition(-weights, 3, axis=1)[:, :4]
    weights = np.take_along_axis(weights, top, axis=1)
    weights /= weights.sum(1, keepdims=True)
    data = np.column_stack((xy, z, uv.reshape(-1, 2), weights, top)).astype("f4")
    return data, grid(nx, ny), joints


class Rigidity:
    """Screened Poisson skinning on a rectangular 3D mesh.
    Match rotated rest edges and soft position constraints at once. The precomputed
    cosine inverse uses free (Neumann) boundaries. Outputs an XYZ surface, not pixels.
    """

    def __init__(self, data, nx, ny, njoint, radius):
        xyz = data[:, :3].reshape(ny, nx, 3)
        self.stepX = np.diff(xyz, axis=1)
        self.stepY = np.diff(xyz, axis=0)
        self.uv = data[:, 3:5].copy()
        self.initial = data.copy()
        # Precompute soft screen and stiffness at metric scale of a rest cell.
        self.gx = 1 / max(1e-6, float(self.stepX[0, 0, 0]) ** 2)
        self.gy = 1 / max(1e-6, float(self.stepY[0, 0, 1]) ** 2)
        self.s = 1.0 / radius**2
        fx = 4 * np.sin(0.5 * np.pi * np.arange(nx) / nx) ** 2
        fy = 4 * np.sin(0.5 * np.pi * np.arange(ny) / ny) ** 2
        self.inv = np.asarray(1.0 / (self.s + self.gx * fx[None, :] + self.gy * fy[:, None]), "f4")[
            :, :, None
        ]
        self.w = np.zeros((len(data), max(4, njoint)), dtype="f4")
        np.put_along_axis(self.w, data[:, 9:13].astype("i4"), data[:, 5:9], axis=1)
        self.w = self.w[:, :njoint].reshape(ny, nx, njoint)
        self.rest = xyz
        self.count = njoint
        # Only position and UV matter in the identity pass.
        self.initial[:, 5:] = 0.0
        self.initial[:, 5] = 1.0
        self.base = np.repeat(np.eye(4)[None], 32, axis=0)

    def solve(self, mats):
        from scipy.fft import dctn, idctn

        # Three position RHSes, evaluated in float32 and in no particular time order.
        fields = np.einsum(
            "ijk,kmn->ijmn", self.w, mats[: self.count, :3].astype("f4"), optimize=False
        )
        R = fields[:, :, :, :3]
        tr = fields[:, :, :, 3]
        vec = lambda r, x: np.einsum("...ij,...j->...i", r, x)
        rhs = (vec(R, self.rest) + tr) * self.s
        ex = vec((R[:, 1:] + R[:, :-1]) * (0.5 * self.gx), self.stepX)
        ey = vec((R[1:] + R[:-1]) * (0.5 * self.gy), self.stepY)
        rhs[:, 1:] += ex
        rhs[:, :-1] -= ex
        rhs[1:] += ey
        rhs[:-1] -= ey
        u = dctn(rhs, axes=(0, 1), type=2, norm="ortho")
        solution = idctn(u * self.inv, axes=(0, 1), type=2, norm="ortho")
        self.initial[:, :3] = solution.reshape(-1, 3)
        return self.initial


class Layer:
    def __init__(self, stage, spec, textures, duration):
        self.spec = spec
        self.id = spec["id"]
        if spec.get("blend", "over") not in ("over", "add"):
            raise ValueError("Choose over or add")
        if spec.get("stiffness_px", 0) < 0:
            raise ValueError("Negative stiffness")
        self.texture = textures[spec["asset"]]
        self.texels = spec.get("cels", [[0, spec["asset"], [0, 0, *self.texture.size]]])
        self.cells = []
        for stamp, asset, rect in self.texels:
            im = textures[asset]
            tw, th = im.size
            x, y, x1, y1 = rect
            if not (0 <= x < x1 <= tw and 0 <= y < y1 <= th) or (
                self.cells and self.cells[-1][0] >= stamp
            ):
                raise ValueError(f"{self.id}: invalid cel")
            self.cells.append((stamp, im, (x / tw, y / th, (x1 - x) / tw, (y1 - y) / th)))
        if not self.cells or self.cells[0][0] != 0:
            raise ValueError("Start first cel at 0")
        x, y, x1, y1 = self.texels[0][2]
        self.dims = spec.get("dimensions", [x1 - x, y1 - y])
        verts, ibo, self.joints = skin(spec, self.dims, duration)
        self.chains = compile_arms(spec, self.joints, duration)
        self.constraint = None
        if spec.get("stiffness_px", 0) > 0:
            nx, ny = spec.get("grid", [105, 73] if spec.get("bones") else [2, 2])
            self.constraint = Rigidity(verts, nx, ny, len(self.joints), spec["stiffness_px"])
        self.geom = stage.mesh(
            V, F, "3f 2f 4f 4f", ["rest", "tex", "weights", "indices"], verts, ibo
        )
        self.stage = stage
        self.levels = spec.get("alpha_levels", [0.0, 1.0])
        if not 0 <= self.levels[0] < self.levels[1] <= 1:
            raise ValueError("Alpha levels")
        self.pose = anim(spec["pose"], 6, duration, spec.get("spring"), spec.get("mode", "limited"))
        self.size = anim(spec.get("scale", [1.0]), 1, duration)
        self.tint = anim(spec.get("tint", [1.0, 1.0, 1.0, 1.0]), 4, duration)
        self.anchor = np.array(
            spec.get("pivot", [self.dims[0] * 0.5, self.dims[1] * 0.5, 0.0]), float
        )
        self.bind = spec.get("bind")
        self.static = np.repeat(np.eye(4)[None], 32, axis=0)
        self.gain = anim(spec.get("gain", [1.0]), 1, duration)

    def draw(self, t, lens, view, parents, skip=False):
        pose = self.pose(t)
        model = transform(self.anchor, pose, self.size(t)[0])
        model[:3, 3] -= self.anchor
        if self.bind:
            model = parents[self.bind] @ model
        mats = self.static
        evaluate(mats, self.joints, self.chains, t)
        for i, (name, _parent, _anchor, _seq) in enumerate(self.joints):
            parents[self.id + "/" + name] = model @ mats[i]
        tint = self.tint(t)
        if skip or tint[-1] <= 0.0:
            return
        _, tex, region = next(c for c in self.cells[::-1] if c[0] <= t + 1.0e-8)
        tex.use(0)
        self.stage.blend(self.spec.get("blend", "over"))
        if self.constraint is not None:
            self.geom.stream(self.constraint.solve(mats))
            mats = self.constraint.base
        self.geom.program["bones"].write(
            np.ascontiguousarray(mats.transpose(0, 2, 1), "f4").tobytes()
        )
        self.geom.draw(
            tex0=0,
            rect=region,
            tint=tint,
            levels=self.levels,
            gain=float(self.gain(t)[0]),
            lens=lens.ndc(),
            focal=lens.f,
            model=view @ model,
        )


class Layers:
    """A trusted scene class. Rig is plain JSON; it cannot select executable code."""

    def __init__(self, stage, assets, view, clean, rig_key="rig"):
        self.s = stage
        self.clean = clean
        rig = json.loads(assets[rig_key].read_text(encoding="utf-8-sig"))
        duration = rig["duration"]
        if not 0 < duration <= 7200:
            raise ValueError("Duration")
        self.duration = duration
        viewdef = rig["views"][view]
        x, y, w, h = viewdef["box"]
        if min(w, h) <= 0 or abs(w / h - stage.size[0] / stage.size[1]) > 0.003:
            raise ValueError("View aspect mismatch")
        self.lens = Lens((x, y, w, h), viewdef.get("distance", 1700.0))
        if not self.lens.f > 0:
            raise ValueError("Lens distance must be positive")
        self.pivot = viewdef.get("anchor", [x + 0.5 * w, y + 0.5 * h, 0.0])
        self.cam = anim(viewdef.get("pose", [0.0] * 6), 6, duration, mode="arc")
        self.shutter = rig.get("samples", 2)
        if type(self.shutter) != int or not 1 <= self.shutter <= 64:
            raise ValueError("Expected 1 to 64 samples")
        pieces = []
        labels = set()
        images = {}
        for spec in rig["layers"]:
            cfg = {**spec, **spec.get("views", {}).get(view, {})}
            name = cfg["id"]
            if not name or "/" in name or name in labels:
                raise ValueError("Duplicate or empty layer ID")
            labels.add(name)
            for a in [cfg["asset"]] + [cel[1] for cel in cfg.get("cels", [])]:
                if a not in images:
                    images[a] = stage.texture(assets[a], False)
            pieces.append(Layer(stage, cfg, images, duration))
        available = set()
        for p in pieces:
            if p.bind and p.bind not in available:
                raise ValueError(f"Unknown or forward attachment {p.bind}")
            available.update(p.id + "/" + j[0] for j in p.joints)
        self.pieces = pieces
        if not pieces:
            raise ValueError("Missing layers")

    def samples(self, t):
        return self.shutter

    def frame(self, t):
        self.s.begin()
        cam = np.eye(4) if self.clean else np.linalg.inv(transform(self.pivot, self.cam(t)))
        shared = {}
        for layer in self.pieces:
            layer.draw(t, self.lens, cam, shared, self.clean and layer.spec.get("fx", False))
        return self.s.screen


if __name__ == "__main__":
    if len(sys.argv) < 3:
        raise SystemExit(
            "python layers.py PLAN.json OUTPUT.mp4 [--view wide] [--clean] [--mute] [--half]"
        )
    plan = Path(sys.argv.pop(1))
    cli(plan, {"layers": Layers})
