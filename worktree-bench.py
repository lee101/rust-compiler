"""Compare isolated stable Cargo targets with fast-snapshot across new worktrees."""

import os
import shutil
import subprocess as sp
import sys
import tempfile
from pathlib import Path
from statistics import median
from time import perf_counter

here = Path(__file__).resolve().parent
runner = "fast-snapshot"
project = sys.argv[2] if len(sys.argv) > 2 else "rust2blood"
fixtures = {
    "rust2blood": ("runtime/rustls/probe/package.blood", "rust2blood 0.1.0"),
    "rust-to-mojo": ("mojo_rt", "rust-to-mojo: translate"),
}
mode = sys.argv[1] if len(sys.argv) > 1 else "check"
if mode not in ("check", "build") or project not in fixtures:
    sys.exit("usage: worktree-bench.py [check|build] [rust2blood|rust-to-mojo]")
source = here.parent / project
runtime, marker = fixtures[project]
if not (source / "Cargo.toml").is_file():
    sys.exit(f"Expected a sibling checkout at {source}. See README.md.")


def measure(tree, fast):
    cmd = (
        [here / runner, mode]
        if fast
        else ["cargo", "+stable", mode, "--target-dir", "baseline"]
    )
    start = perf_counter()
    sp.run(
        [*cmd, "--frozen"], cwd=tree, check=True, env=dict(os.environ, RUSTC_WRAPPER="")
    )
    elapsed = perf_counter() - start
    if mode == "build":
        binary = tree / (f"target/{runner}" if fast else "baseline") / "debug" / project
        help_text = sp.check_output([binary, "--help"], text=True)
        if not help_text.startswith(f"{project} {tree.name} "):
            raise RuntimeError("stale executable")
    return elapsed


with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    seed = root / "seed"
    sp.run(["git", "init", "-q", seed], check=True)
    inputs = ["src", runtime, "Cargo.lock", "Cargo.toml"]
    if project == "rust2blood" and (source / "runtime/openssl/provider.c").exists():
        inputs.append("runtime/openssl/provider.c")
    for name in inputs:
        path = source / name
        if path.is_dir():
            shutil.copytree(path, seed / name)
        else:
            (seed / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, seed / name)
    main = seed / "src/main.rs"
    template = main.read_text()
    if marker not in template:
        raise RuntimeError("fixture help text changed")
    main.write_text(template.replace(marker, f"{project} seed {marker}", 1))
    os.utime(main, (1700000000, 1700000000))
    sp.run(["git", "add", "."], cwd=seed, check=True)
    sp.run(
        [
            "git",
            "-c",
            "user.name=bench",
            "-c",
            "user.email=bench@example.invalid",
            "commit",
            "--no-gpg-sign",
            "-qm",
            "snapshot",
        ],
        cwd=seed,
        check=True,
    )
    seed_time = measure(seed, True)
    print(f"{runner} seed: {seed_time:.3f}s", flush=True)
    total = {True: seed_time, False: 0.0}
    ratios = []
    for i in range(3):
        tree = root / f"edit{i}"
        sp.run(["git", "worktree", "add", "-q", "--detach", tree], cwd=seed, check=True)
        (tree / "src/main.rs").write_text(
            template.replace(marker, f"{project} {tree.name} {marker}", 1)
        )
        os.utime(tree / "src/main.rs", (1700000000, 1700000000))
        times = {
            fast: measure(tree, fast)
            for fast in ([True, False] if i % 2 else [False, True])
        }
        ratios.append(times[False] / times[True])
        for fast, elapsed in times.items():
            total[fast] += elapsed
        print(
            f"{mode}: stable {times[False]:.3f}s {runner} {times[True]:.3f}s {ratios[-1]:.2f}x",
            flush=True,
        )
        shutil.rmtree(tree / "baseline")
    print(f"median paired speedup {median(ratios):.2f}x")
    print(f"speedup including seed {total[False] / total[True]:.2f}x")
