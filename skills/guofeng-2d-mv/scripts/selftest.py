"""Local smoke tests. No project, service, model or existing file required."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

import av
import numpy as np
import soundfile
from film import encoder
from layers import Rigidity, compile_arms, evaluate, skin
from motion import Keys, Lens, arm_ik, inertia
from plan import file_hash, load_plan, rebind
from qa import audit
from review import build
from scipy.fft import dctn
from stage import Stage


class TestWorkflow(unittest.TestCase):
    def test_camera_roundtrip(self):
        lens = Lens((7, 8, 640, 360), 1730)
        q = np.array([[0, 0], [317, 107], [900, -75]], float)
        np.testing.assert_allclose(lens.project(lens.bind(q, [-23.0, 164.0, 490.0])), q, atol=1e-10)

    def test_keys_and_clock(self):
        with self.assertRaises(ValueError):
            Keys([[0.45, 0], [0.45, 1]])
        with self.assertRaises(ValueError):
            Keys([[1.0, 0], [0.12, 1]])
        anim = Keys([[0, 0.0], [0.4, 21.0], [1.0, 25.0]])
        self.assertEqual(anim(2.0), 25.0)
        f = inertia(anim, 1.0, 2.0, 0.69)
        a = [f(t) for t in [0.2, 0.9, 0.45]]
        b = [f(t) for t in [0.45, 0.9, 0.2]][::-1]
        np.testing.assert_allclose(a, b, atol=1e-8)

    def test_arm(self):
        a, w, err = arm_ik([0, 0, 0], [9, 0, 0], [0, 4, 0], 3, 4)
        self.assertAlmostEqual(err, 2.0001)
        self.assertAlmostEqual(np.linalg.norm(a - w), 4.0)
        self.assertAlmostEqual(np.linalg.norm(a), 3.0)
        with self.assertRaises(ValueError):
            arm_ik([0, 0, 0], [2, 0, 0], [1, 0, 0], 1, 2)

    def test_joint_and_skin(self):
        spec = dict(
            grid=[17, 13],
            bones=[
                dict(id="a", pivot=[10, 5, 0], zones=[[9, 10, 3, 5, 0, 13]]),
                dict(id="b", pivot=[9, 12, 1], parent="a", zones=[[7, 16, 5, 3, 0, 15]]),
            ],
            ik=[
                dict(
                    upper="a",
                    lower="b",
                    end=[4, 17, 0],
                    pole=[15, 14, 0],
                    target=[[0, 4, 17, 0], [0.5, 0, 10, 1], [1, 5, 14, 3]],
                )
            ],
        )
        mesh, ibo, joints = skin(spec, [20, 24], 1.0)
        np.testing.assert_allclose(mesh[:, 5:9].sum(1), 1.0, atol=1e-6)
        chains = compile_arms(spec, joints, 1.0)
        arm = chains[1][1]
        mats = np.repeat(np.eye(4)[None], 32, axis=0)
        solve = Rigidity(mesh, 17, 13, len(joints), 3.0)
        np.testing.assert_allclose(solve.solve(mats)[:, :3], mesh[:, :3], atol=5e-5)
        for t in np.arange(0.0, 1.0, 1.0 / 240):
            self.assertLess(evaluate(mats, joints, chains, t), 1e-7)
            np.testing.assert_allclose(
                mats[1] @ np.r_[arm.e, 1.0], mats[2] @ np.r_[arm.e, 1.0], atol=1e-7
            )
            np.testing.assert_allclose((mats[2] @ np.r_[arm.w, 1.0])[:3], arm.target(t), atol=1e-7)
        spec["ik"][0]["target"] = [-200, 10, 0]
        with self.assertRaises(ValueError):
            evaluate(mats, joints, compile_arms(spec, joints, 1.0), 0.5)

    def test_source_and_timing(self):
        with tempfile.TemporaryDirectory() as temp:
            d = Path(temp)
            f = d / "test.json"
            pin = d / "pose.txt"
            pin.write_text("first", encoding="utf8")
            data = dict(
                version=1,
                fps=60,
                views=dict(wide=[640, 360]),
                assets=dict(q=dict(path="pose.txt", source="test", sha256=file_hash(pin))),
                shots=[
                    dict(id="s1", start=0, stop=10, action="up", renderer="m", uses=["q"]),
                    dict(id="s2", start=10, stop=30, action="down", renderer="m", uses=["q"]),
                ],
            )

            def check():
                f.write_text(json.dumps(data), encoding="utf8")
                return load_plan(f)[0]["frames"]

            self.assertEqual(check(), 30)
            for key, bad in [
                ("start", 9),
                ("start", 11),
                ("stop", 10),
                ("id", "s1"),
                ("uses", ["other"]),
                ("bindings", {"rig": "other"}),
            ]:
                original = data["shots"][1].copy()
                data["shots"][1][key] = bad
                with self.assertRaises(ValueError):
                    check()
                data["shots"][1] = original
            self.assertEqual(check(), 30)
            pin.write_text("edited", encoding="utf8")
            with self.assertRaises(ValueError):
                check()
            rebind(f, d / "next.json", ["q"])
            self.assertEqual(load_plan(d / "next.json")[0]["frames"], 30)
            with self.assertRaises(FileExistsError):
                rebind(f, d / "next.json", ["q"])
            with self.assertRaises(ValueError):
                load_plan(f)

    def test_audio_video_review(self):
        # Round-trip a 200 ms calibration pulse through both the audit and the review page.
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            video = d / "calibration.mp4"
            pulse = np.zeros(9600, dtype=np.float32)
            pulse[600:1000] = np.random.default_rng(9).normal(0, 0.1, 400)
            soundfile.write(d / "pulse.wav", pulse, 48000)
            frames = np.empty((12, 54, 96, 3), dtype=np.uint8)
            frames[:] = np.arange(40, 220, 15, dtype=np.uint8)[:, None, None, None]
            args = [
                encoder(),
                "-loglevel",
                "error",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "rgb24",
                "-s",
                "96x54",
                "-r",
                "60",
                "-i",
                "pipe:0",
                "-i",
                str(d / "pulse.wav"),
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                str(video),
            ]
            subprocess.run(args, input=frames.tobytes(), check=True)
            result = audit(video)
            self.assertEqual(result["errors"], [])
            self.assertEqual(result["size"], [96, 54])
            self.assertEqual(result["frames"], 12)
            self.assertEqual(result["audio"]["rate"], 48000)
            self.assertGreater(result["audio"]["peak"], 0)
            self.assertIn("unexpected audio", audit(video, mute=True)["errors"])
            spec = d / "review.json"
            spec.write_text(
                json.dumps(dict(title="QA", versions=[dict(name="test", file=video.name)])),
                encoding="utf8",
            )
            html = d / "review.html"
            build(spec, html)
            self.assertIn(video.name, html.read_text(encoding="utf8"))

    def test_runtime(self):
        self.assertTrue(av.__version__ and soundfile.__version__ and callable(dctn))
        video = encoder()
        result = subprocess.run(
            [video, "-hide_banner", "-encoders"], check=True, capture_output=True
        )
        self.assertIn(b"libx264", result.stdout)
        self.assertIn(b"aac", result.stdout)
        stage = Stage((32, 18))
        try:
            print("OpenGL", stage.info)
            stage.begin()
            self.assertEqual(len(stage.read()), 32 * 18 * 3)
        finally:
            stage.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
