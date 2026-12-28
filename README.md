# rust-compiler

Tools for measuring Rust compiler performance and reducing rebuild time
across Git worktrees. This is not a fork or distribution of rustc.

| Tool | Purpose |
| --- | --- |
| [fast-snapshot](fast-snapshot) | Reuse incremental compiler state across edits in small binary crates. |
| [fast-dev](fast-dev) | Share dependency builds while separating workspace artifacts. |
| [profile-suites.py](profile-suites.py) | Measure compiler phases for selected Rust crates. |
| [phase-report](phase-report) | Convert rustc self-profiles to per-event timings. |

## fast-snapshot

Reuse Rust incremental builds across Git worktrees. Each worktree gets its
own executable, but Cargo sees one stable source path and one build cache.
This is an experimental development tool for small, trusted, single-binary
projects, not a compiler patch or a replacement for release builds.

## Try it

Requires macOS or Linux, Git, Python 3.11+, rustup and a nightly toolchain
with the Cranelift backend. Tested on Apple silicon.

```sh
git clone https://github.com/lee101/rust-compiler.git
export PATH="$PWD/rust-compiler:$PATH"
rustup toolchain install nightly --profile minimal
rustup component add rustc-codegen-cranelift-preview --toolchain nightly

cd /path/to/your/rust/repository
cargo +nightly fetch --locked
fast-snapshot check
fast-snapshot build
```

Run from the Git root. On success, the executable is at
`target/fast-snapshot/debug/<package-name>`. A failed build leaves the
last successful executable in place. Check the exit status before running it.

## How it works

1. Take an exclusive lock in the repository's common Git directory.
2. Stage the package at a fixed path. Compare bytes in bounded chunks, not
   timestamps. Leave unchanged files in place and remove deleted inputs.
3. Run frozen nightly Cargo with Cranelift and debug symbols disabled.
4. For builds, atomically publish an independent executable in the requesting
   worktree. Prefer copy-on-write on macOS or Linux with FICLONE; fall back
   to a regular copy. Release the lock so the next worktree can reuse state.

Concurrent requests queue. Don't edit files during staging. The last source
snapshot and build cache stay in `fast-snapshot-v1` under
`git rev-parse --git-common-dir`. To reclaim space, remove only that
subdirectory while no builds are running. There is no automatic eviction.

## Limitations

Use only with mutually trusted worktrees. The runner copies `Cargo.toml`,
`Cargo.lock` and all of `src/`, including ignored files. Keep secrets out
of these paths. It also stages the specific runtime inputs needed by the
two benchmark projects. Other external inputs are not copied.

Use normal Cargo for workspaces, multiple binaries, build scripts, path
dependencies, symlinks, local Cargo configuration, code that depends on its
checkout path, testing and release builds. Not all unsupported cases are
detected. Compiler diagnostics may refer to the staged copy; edit the original.

## Alternative: fast-dev

From a trusted checkout, use `fast-dev check`, `fast-dev build` or
`fast-dev test` for nightly Cranelift with checksum freshness. This runs
in the worktree instead of staging a snapshot. It uses one shared
`fast-dev-v2` build directory under Git's common directory and a unique
`fast-dev-env` wrapper path per worktree. Outputs go to `target/fast-dev`.
Use one workspace per repository; external path dependencies are not
isolated. Both runners disable sccache and debug symbols for their commands.
For one-off builds, `FAST_ONESHOT=1 fast-dev build` disables incremental
compilation and uses 16 codegen units.

## Compiler profiling

Run from this checkout with nightly Rust. The first command fetches the
dependencies for a single workload before profiling. Subsequent runs can
omit `--fetch` to stay offline. To enable per-event reports:

```sh
./profile-suites.py --fetch trait
cargo build --locked --manifest-path phase-report/Cargo.toml
SAMPLE_DIR=samples ./profile-suites.py --extended --fetch > phases.jsonl
```

Select `trait`, `macro`, `large`, `codegen` or a crate name. The default
set has four workloads; `--extended` adds six. Each JSON line describes
one target rustc invocation, not total Cargo time. TSV columns are event,
self-time in nanoseconds and invocation count. Parallel times can overlap.
These are local probes, not official competition results.

## Measurements

On an Apple M4, the updated snapshot runner versus the original
[`b1920d3`](https://github.com/lee101/rust-compiler/commit/b1920d3) measured the following median paired
speedups over six pairs of warm builds:

| Input | No change | Edited help text or constant |
| --- | ---: | ---: |
| 1,000 staged files and 8 MiB embedded asset | 1.88x | 1.47x |
| rust2blood at 4781267 | 1.08x | 1.03x |

The synthetic fixture measures file staging, not parsing 1,000 Rust modules.

The next staging change reuses directory-entry file types and compares
small files without allocating a buffered reader per file. Against
`f8155c7` on an M4, the 1,000-file fixture gave these median paired ratios:

| Scope | No change | One edit |
| --- | ---: | ---: |
| Stage only, without the embedded asset (12 pairs) | 1.98x | 1.86x |
| Complete warm build, including the asset (6 pairs) | 1.21x | 1.04x |

These are separate comparisons, not cumulative speedups. The machine was
busy, so small differences in complete builds may be noise.

An earlier Apple M4 run of the original runner on [rust2blood](https://github.com/lee101/rust2blood)
with a different CLI help string in each fresh worktree:

| Worktree | Stable Cargo, isolated target | Warm fast-snapshot |
| --- | ---: | ---: |
| 1 | 26.532 s | 5.564 s |
| 2 | 35.619 s | 4.106 s |
| 3 | 55.532 s | 10.520 s |

Median paired speedup: **5.28x**. Including an additional 11.157 s seed
build, the three requests took 31.347 s versus 117.683 s (**3.75x**).
The machine was under variable load. This compares whole workflows with
different caches, compiler backends and debug settings, not cold compiler
performance. The benchmark verifies each binary's help output.
For a tiny dependency-free smoke fixture, staging overhead outweighed reuse:
the same harness measured 0.73x median speedup (a slowdown).

## Test and benchmark

```sh
# From this checkout; the test uses a temporary dependency-free project.
python3 test_snapshot.py

# Alternate warm builds with the original runner (requires Git history).
python3 refresh-bench.py b1920d3
python3 refresh-bench.py f8155c7
python3 refresh-bench.py --stage f8155c7

# Optional: use a sibling checkout and prefetch its locked dependencies.
git clone --depth 1 https://github.com/lee101/rust2blood.git ../rust2blood
cargo +stable fetch --locked --manifest-path ../rust2blood/Cargo.toml
python3 worktree-bench.py build rust2blood
```

The test covers equal-size edits with identical timestamps, concurrent
requests, worktree isolation and a deleted module. The benchmark also
accepts `check` instead of `build`, and `rust-to-mojo` as a sibling fixture.

## License

[MIT](LICENSE)
