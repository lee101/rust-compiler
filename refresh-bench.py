"""Time complete warm builds in a throwaway tree against an earlier runner."""

import os
import subprocess as sp
import sys
import tempfile
from pathlib import Path
from statistics import median
from time import perf_counter

here = Path(__file__).resolve().parent
revision = sys.argv[1] if len(sys.argv) > 1 else "b1920d3"
with tempfile.TemporaryDirectory() as tmp:
    previous = Path(tmp) / "previous"
    previous.write_bytes(
        sp.check_output(["git", "show", f"{revision}:fast-snapshot"], cwd=here)
    )
    previous.chmod(0o700)
    project = Path(tmp) / "fixture"
    sp.run(["git", "init", "-q", project], check=True)
    src = project / "src"
    src.mkdir()
    (src / "main.rs").touch()
    (project / "Cargo.toml").write_text(
        '[package]\nname="probe"\nversion="0.1.0"\nedition="2021"\n'
    )
    sp.run(
        ["cargo", "+nightly", "generate-lockfile", "--offline"], cwd=project, check=True
    )
    for i in range(1000):
        (src / f"item{i}.rs").write_text(f"pub const X: u32 = {i};\n")
    (src / "asset").write_bytes(b"x" * (8 * 1024 * 1024))
    binary = project / "target/fast-snapshot/debug/probe"
    runners = [previous, here / "fast-snapshot"]

    def build(idx, value):
        (src / "main.rs").write_text(
            'fn main(){let b=std::hint::black_box(include_bytes!("asset"));'
            f'println!("{value} {{}}",b[0]);}}'
        )
        os.utime(src / "main.rs", (1700000000, 1700000000))
        start = perf_counter()
        sp.run([runners[idx], "build"], cwd=project, check=True, stderr=sp.DEVNULL)
        elapsed = perf_counter() - start
        if sp.check_output([binary], text=True) != f"{value} 120\n":
            raise RuntimeError("stale output")
        return elapsed

    build(0, 100)
    build(1, 101)
    for edit in (False, True):
        pairs = []
        for i in range(6):
            pair = [0.0, 0.0]
            for j, idx in enumerate((i % 2, 1 - i % 2)):
                pair[idx] = build(idx, 102 + 2 * i + j if edit else 101)
            pairs.append(pair)
        print(
            "edit" if edit else "no-op",
            "old/new seconds:",
            *[round(median(t), 4) for t in zip(*pairs)],
            "paired speedup:",
            round(median(a / b for a, b in pairs), 3),
            flush=True,
        )
