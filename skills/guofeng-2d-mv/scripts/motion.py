"""Frame-addressable animation primitives. Units: seconds, degrees, design pixels; Y down, Z toward viewer."""

from math import cos, exp, radians, sin, sqrt

import numpy as np
from scipy.interpolate import CubicSpline, PchipInterpolator


def unit(x):
    x = np.asarray(x, dtype=float)
    n = np.linalg.norm(x)
    if n < 1e-9:
        raise ValueError("Degenerate axis")
    return x / n


def smooth(a, b, t):
    u = min(1.0, max(0.0, (t - a) / (b - a)))
    return u * u * (3 - 2 * u)


def bell(t, peak, width):
    return exp(-(((t - peak) / width) ** 2))


class Keys:
    """Any number of channels per time. Monotone interpolation for limits, cubic clamped for gesture arcs."""

    def __init__(self, rows, mode="limited"):
        values = np.asarray(rows, dtype=float)
        if (
            values.ndim != 2
            or len(values) < 2
            or not np.isfinite(values).all()
            or np.any(np.diff(values[:, 0]) <= 0)
        ):
            raise ValueError("Finite, increasing key times required")
        self.t = values[:, 0]
        y = values[:, 1] if values.shape[1] == 2 else values[:, 1:]
        if mode not in ("limited", "arc", "natural"):
            raise ValueError(mode)
        self.fn = (
            PchipInterpolator(self.t, y)
            if mode == "limited"
            else CubicSpline(self.t, y, bc_type="clamped" if mode == "arc" else "natural")
        )

    def __call__(self, t):
        return self.fn(min(self.t[-1], max(self.t[0], t)))

    def derivative(self, t, order=1):
        return self.fn(min(self.t[-1], max(self.t[0], t)), nu=order)


def inertia(driver, duration, hz, damping=0.7, step=1 / 240, lead=0.0):
    """Bake damped physical response once; sampling order and output FPS cannot change it."""
    w = 6.283185307 * hz
    if not (0 < w * step <= 0.45 and step > 0 and duration > 0 and 0 < damping <= 1.5):
        raise ValueError("Decrease integration step or correct damping")
    x = np.asarray(driver(0.0), float).reshape(-1).copy()
    v = x * 0
    rows = [[0.0, *x]]
    for i in range(1, int(np.ceil(duration / step)) + 2):
        t = i * step
        a = (driver(t + lead) - x) * (w * w) - 2.0 * w * damping * v
        v += a * step
        x += v * step
        rows.append([t, *x])
    return Keys(rows, "natural")


def rot(rx=0.0, ry=0.0, rz=0.0):
    a, b, c = map(radians, (rx, ry, rz))
    sa, sb, sc = sin(a), sin(b), sin(c)
    ca, cb, cc = cos(a), cos(b), cos(c)
    return np.array(
        [
            [cc * cb, cc * sb * sa - sc * ca, cc * sb * ca + sc * sa],
            [sc * cb, sc * sb * sa + cc * ca, sc * sb * ca - cc * sa],
            [-sb, cb * sa, cb * ca],
        ]
    )


def arm_ik(shoulder, wrist, pole, upper, lower):
    """Solve fixed bone lengths using an elbow pole. Return elbow, reachable wrist, clamp error."""
    if min(upper, lower) <= 0:
        raise ValueError("Bone lengths must be positive")
    s, w, p = map(lambda x: np.asarray(x, dtype=float), (shoulder, wrist, pole))
    u = unit(w - s)
    raw = np.linalg.norm(w - s)
    d = np.clip(raw, abs(upper - lower) + 1.0e-4, upper + lower - 1.0e-4)
    v = unit((p - s) - u * np.dot(p - s, u))
    x = (d * d + upper * upper - lower * lower) * 0.5 / d
    return s + u * x + v * sqrt(max(0.0, upper * upper - x * x)), s + u * d, float(abs(raw - d))


class Lens:
    def __init__(self, box, distance):
        x, y, w, h = box
        self.box = tuple(map(float, box))
        self.center = np.array([x + 0.5 * w, y + 0.5 * h])
        self.f = float(distance)

    def project(self, xyz):
        a = np.asarray(xyz)
        return self.center + (a[..., :2] - self.center) * (self.f / (self.f - a[..., 2:3]))

    def bind(self, xy, z):
        """Projective texturing: return the rest surface which projects exactly onto the original art."""
        a = np.asarray(xy, dtype=float)
        z = np.broadcast_to(np.asarray(z), a.shape[:-1])[..., None]
        return np.concatenate((self.center + (a - self.center) * (1.0 - z / self.f), z), axis=-1)

    def ndc(self):
        x, y, w, h = self.box
        return (x + w * 0.5, y + h * 0.5, 2.0 / w, 2.0 / h)


def ribbon(points, width):
    """Strip with screen-space normals; pass ordered XYZ points and one half-width per point."""
    p = np.asarray(points, float)
    v = np.gradient(p[:, :2], axis=0)
    n = np.stack([-v[:, 1], v[:, 0], v[:, 0] * 0], axis=-1)
    n *= np.broadcast_to(width, (len(p),))[:, None] / np.maximum(
        1.0e-8, np.linalg.norm(n, axis=1)[:, None]
    )
    return np.stack((p - n, p + n), axis=1)
