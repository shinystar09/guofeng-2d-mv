"""Copy the bundled scene to a fresh directory, render it and run media checks."""

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parent
SCENE = KIT.parent / "assets" / "demo"


def run(folder, script, *args):
    subprocess.run(
        [sys.executable, "-X", "utf8", "-B", str(KIT / script), *args], cwd=folder, check=True
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path, help="new directory for an editable copy")
    p.add_argument("--view", default="wide", choices=["draft", "wide", "full", "long"])
    p.add_argument(
        "--prepare", action="store_true", help="copy the scene without running the encoder"
    )
    p.add_argument("--preset", choices=["veryfast", "fast", "medium", "slow"], default="fast")
    p.add_argument(
        "--compare",
        action="store_true",
        help="also render a locked camera and build an offline review page",
    )
    args = p.parse_args()
    dest = args.output.resolve()
    if dest.exists() or dest.is_relative_to(SCENE):
        p.error("Choose a new directory outside the source scene")
    shutil.copytree(SCENE, dest)
    if args.prepare:
        print(dest)
        return
    run(dest, "assemble.py", "recipe.json", "plan.json")

    def render(name, *options):
        run(
            dest,
            "layers.py",
            "plan.json",
            name + ".mp4",
            "--view",
            args.view,
            "--preset",
            args.preset,
            *options,
        )
        run(
            dest,
            "qa.py",
            name + ".mp4",
            "--plan",
            "plan.json",
            "--view",
            args.view,
            "--report",
            name + "-check.json",
            "--board",
            name + "-board.jpg",
        )

    render("demo")
    run(dest, "rig_audit.py", "plan.json", "yan", "--rig", "gesture", "--report", "mesh.json")
    if args.compare:
        render("locked", "--clean")
        points = [
            [0, "起势"],
            [55, "收腕"],
            [73, "沉肩"],
            [87, "出手"],
            [96, "伸臂"],
            [163, "滑行"],
        ]
        ui = dict(
            title="燕回 · 动作审片",
            loop=[42, 134, "循环出手"],
            versions=[
                dict(file="demo.mp4", name="运镜版", poster=96, marks=points),
                dict(file="locked.mp4", name="固定机位", poster=96, marks=points),
            ],
        )
        (dest / "review.json").write_text(
            json.dumps(ui, ensure_ascii=False, indent=2), encoding="utf8"
        )
        run(dest, "review.py", "review.json", "review.html")
    print(dest / "demo.mp4")


if __name__ == "__main__":
    main()
