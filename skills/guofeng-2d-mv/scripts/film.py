"""Explicit renderer registry, integer-frame edit decisions and sample-aligned audio."""

import argparse
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import numpy as np
from PIL import Image
from plan import file_hash, load_plan
from stage import Stage


def encoder():
    if shutil.which("ffmpeg"):
        return shutil.which("ffmpeg")
    from imageio_ffmpeg import get_ffmpeg_exe

    return get_ffmpeg_exe()


def mix(m, assets, output):
    """Existing audio only. Cut in seconds, place on exact video frame boundaries."""
    from math import gcd

    import soundfile as sf
    from scipy.signal import resample_poly

    rate = 48000
    samp = lambda frame: round(frame * rate / m["fps"])
    track = np.zeros((samp(m["frames"]), 2), dtype="f4")
    for part in m["tracks"]:
        path = assets[part["asset"]]
        x, y = samp(part["start"]), samp(part["stop"])
        with sf.SoundFile(path) as a:
            g = gcd(rate, a.samplerate)
            a.seek(round(a.samplerate * part.get("in", 0)))
            chunk = a.read(
                int(np.ceil((y - x) * a.samplerate / rate)) + 8, dtype="float32", always_2d=True
            )
            if a.samplerate != rate:
                chunk = resample_poly(chunk, rate // g, a.samplerate // g, axis=0)
        if len(chunk) < y - x - 1:
            raise ValueError(f"Track ends before cue: {path.name}")
        if len(chunk) == y - x - 1:
            chunk = np.pad(chunk, ((0, 1), (0, 0)))
        a = chunk[: y - x, :2] * float(part.get("gain", 1.0))
        fade = round(part.get("fade", 0) * rate)
        if fade:
            env = (0.5 - 0.5 * np.cos(np.linspace(0, np.pi, fade)))[:, None]
            a[:fade] *= env
            a[-fade:] *= env[::-1]
        track[x:y] += a
    peak = float(np.max(np.abs(track)))
    if peak < 1e-6 or not np.isfinite(peak):
        raise ValueError("Silent or invalid audio")
    sf.write(output, track * min(1.0, 0.876 / peak), rate, subtype="PCM_24")


class Exposure:
    """Finite centered shutter; no sampling across edits and no optical flow."""

    def __init__(self, stage):
        self.s = stage
        self.acc = stage.target(stage.size)
        self.add = stage.quad("""#version 330
in vec2 uv; uniform sampler2D tex; uniform float weight; out vec4 c;
void main(){ c=texture(tex,uv)*weight; }""")

    def sample(self, shot, t, duration, fps, angle, count):
        if count == 1 or not angle:
            return self.s.read(shot.frame(t))
        self.acc.clear(0, 0, 0, 0)
        for i in range(count):
            at = min(duration - 1e-7, max(0.0, t + ((i + 0.5) / count - 0.5) * angle / fps))
            src = shot.frame(at)
            self.acc.use()
            self.s.blend("add")
            src.color_attachments[0].use(0)
            self.add.draw(tex=0, weight=1.0 / count)
        return self.s.read(self.acc)


def render(plan, registry, args):
    m, assets = load_plan(plan)
    view = args.view or next(iter(m["views"]))
    w, h = m["views"][view]
    if args.samples is not None and not 1 <= args.samples <= 64:
        raise ValueError("Shutter samples: 1–64")
    if args.half:
        w, h = max(2, 2 * round(w / 4)), max(2, 2 * round(h / 4))
    if not all(sh["renderer"] in registry for sh in m["shots"]):
        raise ValueError("Renderer binding missing")
    fps = m["fps"]
    if args.stills is not None and not all(0 <= f < m["frames"] for f in args.stills):
        raise ValueError("Invalid review frame")
    out = Path(args.out).resolve()
    if out in assets.values() or out == Path(plan).resolve():
        raise ValueError("Refusing to overwrite source")
    if args.stills is None and out.suffix.lower() != ".mp4":
        raise ValueError("Expected .mp4")
    if out.exists() and not args.replace:
        raise FileExistsError(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    if args.stills is not None:
        out.mkdir(parents=True, exist_ok=True)
    stage = Stage((w, h))
    exp = Exposure(stage)
    start = time.perf_counter()
    print(f"{stage.info}  {w}x{h}  {fps} fps", flush=True)

    def frames():
        for cut in m["shots"]:
            a, b = cut["start"], cut["stop"]
            numbers = range(a, b) if args.stills is None else [f for f in args.stills if a <= f < b]
            if not numbers:
                continue
            marker = len(stage.refs)
            files = {k: assets[k] for k in cut["uses"]}
            files.update({local: assets[orig] for local, orig in cut.get("bindings", {}).items()})
            obj = registry[cut["renderer"]](stage, files, view, args.clean)
            if hasattr(obj, "duration") and round(obj.duration * fps) != b - a:
                raise ValueError(
                    f"Shot {cut['id']} duration differs from plan. Reassemble before rendering."
                )
            for k in numbers:
                t = (k - a) / fps
                n = args.samples or (obj.samples(t) if hasattr(obj, "samples") else 1)
                if n < 1 or n > 64:
                    raise ValueError("Shutter samples: 1–64")
                pic = exp.sample(obj, t, (b - a) / fps, fps, cut.get("shutter", 0.35), n)
                if k % fps == 0:
                    print(f"{k}/{m['frames']}   {time.perf_counter() - start:.2f}s", flush=True)
                yield k, pic
            if hasattr(obj, "close"):
                obj.close()
            stage.release_from(marker)

    try:
        if args.stills is not None:
            for k, pic in frames():
                dest = (out / f"{k:05d}.png").resolve()
                if dest in assets.values() or dest.parent != out:
                    raise ValueError(
                        "Contact frame would overwrite input or leave output directory"
                    )
                Image.frombytes("RGB", (w, h), pic).save(dest)
            return
        with tempfile.TemporaryDirectory(dir=out.parent, prefix=".takes-") as d:
            temp = Path(d) / "cut.mp4"
            wav = Path(d) / "score.wav"
            audio = []
            if m.get("tracks") and not args.mute:
                mix(m, assets, wav)
                audio = ["-i", str(wav), "-c:a", "aac", "-b:a", "256k", "-ar", "48000"]
            argsff = [
                encoder(),
                "-v",
                "error",
                "-nostdin",
                "-f",
                "rawvideo",
                "-s:v",
                f"{w}x{h}",
                "-pix_fmt",
                "rgb24",
                "-r",
                str(fps),
                "-i",
                "pipe:0",
                *audio,
                "-vf",
                "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
                "-colorspace",
                "bt709",
                "-color_trc",
                "bt709",
                "-color_primaries",
                "bt709",
                "-c:v",
                "libx264",
                "-threads",
                "4",
                "-crf",
                str(args.crf),
                "-preset",
                args.preset,
                "-movflags",
                "+faststart",
                str(temp),
            ]
            with subprocess.Popen(argsff, stdin=subprocess.PIPE) as proc:
                try:
                    for _, pic in frames():
                        proc.stdin.write(pic)
                finally:
                    proc.stdin.close()
                if proc.wait() != 0:
                    raise RuntimeError("Failed to encode video")
            if out.exists() and not args.replace:
                raise FileExistsError(out)
            temp.replace(out)
    finally:
        stage.close()
    print(f"{out}   {time.perf_counter() - start:.2f}s   sha256 {file_hash(out)}", flush=True)


def cli(path, registry):
    p = argparse.ArgumentParser()
    p.add_argument("out")
    p.add_argument("--view")
    p.add_argument("--clean", action="store_true")
    p.add_argument("--mute", action="store_true")
    p.add_argument("--half", action="store_true")
    p.add_argument("--replace", action="store_true")
    p.add_argument("--stills", nargs="+", type=int)
    p.add_argument("--samples", type=int)
    p.add_argument("--crf", type=int, default=15)
    p.add_argument("--preset", default="medium")
    render(path, registry, p.parse_args())
