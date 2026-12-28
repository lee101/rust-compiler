#!/usr/bin/env python3
"""Local rustc phase probes; not CodSpeed's frozen harness."""

import json
import os
import subprocess as sp
import sys
import tempfile
from pathlib import Path
from time import perf_counter


def wrap(args):
    name = os.environ["PROBE_CRATE"]
    if "--crate-name" not in args or args[args.index("--crate-name") + 1] != name:
        os.execvp(args[0], args)
    opts = ["-Ztime-passes", "-Ztime-passes-format=json"]
    if path := os.environ.get("PROBE_TRACE"):
        opts.append(f"-Zself-profile={path}")
    start = perf_counter()
    proc = sp.run(
        [*args, *opts],
        stderr=sp.PIPE,
        close_fds=False,  # Keep Cargo's inherited jobserver descriptors open.
        check=False,
    )
    elapsed = perf_counter() - start
    times = {}
    for line in proc.stderr.splitlines(keepends=True):
        if line.startswith(b"time: {"):
            record = json.loads(line[6:])
            times[record["pass"]] = record["time"]
        else:
            sys.stderr.buffer.write(line)
    if proc.returncode == 0:
        emit = next(arg for arg in args if arg.startswith("--emit="))
        Path(os.environ["PROBE_RESULT"]).write_text(
            json.dumps({"wall": elapsed, "seconds": times, "emit": emit})
        )
    sys.exit(proc.returncode)


if os.environ.get("PROBE_RESULT"):
    wrap(sys.argv[1:])

fetch = "--fetch" in sys.argv
if fetch:
    sys.argv.remove("--fetch")
cases = [
    ("trait", "typenum", "1.20.1", "check", []),
    ("macro", "syn", "2.0.119", "check", ["full"]),
    ("large", "regex-automata", "0.4.18", "check", []),
    ("codegen", "regex-automata", "0.4.18", "build", []),
]
if "--extended" in sys.argv:
    sys.argv.remove("--extended")
    cases.extend(
        [
            ("macro", "serde", "1.0.228", "check", ["derive"]),
            ("macro", "serde_derive", "1.0.228", "check", []),
            ("macro", "libc", "0.2.190", "check", []),
            ("macro", "tokio", "1.53.1", "check", ["rt", "sync", "time", "io-util"]),
            ("macro", "hyper", "1.11.1", "check", ["client", "server", "http1"]),
            ("large", "unicode-normalization", "0.1.26", "check", []),
        ]
    )
for suite, name, version, mode, features in cases:
    if sys.argv[1:] and suite not in sys.argv[1:] and name not in sys.argv[1:]:
        continue
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "src").mkdir()
        (root / "src/lib.rs").write_text(f"extern crate {name.replace('-', '_')};\n")
        (root / "Cargo.toml").write_text(
            '[package]\nname="probe"\nversion="0.1.0"\nedition="2021"\n'
            f'[dependencies.{name}]\nversion="={version}"\nfeatures={json.dumps(features)}\n'
        )
        result = root / "times.json"
        env = dict(
            os.environ,
            PROBE_CRATE=name.replace("-", "_"),
            PROBE_RESULT=str(result),
            RUSTC_WRAPPER=str(Path(__file__).resolve()),
            CARGO_INCREMENTAL="0",
            CARGO_TARGET_DIR=str(root / "target"),
        )
        if samples := os.getenv("SAMPLE_DIR"):
            env["PROBE_TRACE"] = str(root / "trace")
        if fetch:
            sp.run(["cargo", "+nightly", "fetch", "-q"], cwd=root, check=True)
        sp.run(
            ["cargo", "+nightly", mode, "--offline", "-q", "-p", name],
            cwd=root,
            env=env,
            check=True,
        )
        times = json.loads(result.read_text())
        if samples:
            binary = Path(__file__).parent / "phase-report/target/debug/phase-report"
            (trace,) = (root / "trace").glob("*.mm_profdata")
            report = sp.check_output([binary, trace])
            Path(samples).mkdir(exist_ok=True, parents=True)
            (Path(samples) / f"{suite}-{name}.tsv").write_bytes(report)
        print(
            json.dumps(
                {
                    "suite": suite,
                    "crate": name,
                    "version": version,
                    "mode": mode,
                    **times,
                }
            ),
            flush=True,
        )
