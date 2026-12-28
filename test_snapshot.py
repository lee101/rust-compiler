import os
import runpy
import subprocess as sp
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

RUNNER = Path(__file__).resolve().with_name("fast-snapshot")
helpers = runpy.run_path(str(RUNNER))


class SnapshotTest(unittest.TestCase):
    def test_compare_boundaries(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, staged = Path(tmp) / "input", Path(tmp) / "output"
            for size in (0, 4095, 4096, 4097, 4096 + 128 * 1024):
                data = b"x" * size
                source.write_bytes(data)
                staged.write_bytes(data)
                self.assertTrue(helpers["identical"](source, staged))
                staged.write_bytes(data + b"x")
                self.assertFalse(helpers["identical"](source, staged))
                self.assertFalse(helpers["identical"](staged, source))

    def test_stage_rename_and_type_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, staged = root / "source", root / "cached"
            tree = source / "src"
            tree.mkdir(parents=True)
            (tree / "lib.rs").write_bytes(b"version one")
            (tree / "nested").mkdir()
            (tree / "nested/item").touch()
            helpers["stage"](source, staged, ["src"])
            (tree / "lib.rs").rename(tree / "Lib.rs")
            (tree / "nested/item").unlink()
            (tree / "nested").rmdir()
            (tree / "nested").write_bytes(b"flat")
            helpers["stage"](source, staged, ["src"])
            self.assertEqual(set(os.listdir(staged / "src")), {"Lib.rs", "nested"})
            self.assertEqual((staged / "src/Lib.rs").read_bytes(), b"version one")
            self.assertEqual((staged / "src/nested").read_bytes(), b"flat")

    def test_delta_stage(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source"
            dest = Path(tmp) / "stage"
            (source / "src").mkdir(parents=True)
            path = source / "src/file"
            path.write_bytes(b"a" * 131073)
            extra = source / "extra/input"
            extra.parent.mkdir()
            extra.write_bytes(b"other")
            helpers["stage"](source, dest, ["src", "extra/input"])
            cached = dest / "src/file"
            stamp = cached.stat().st_mtime_ns
            helpers["stage"](source, dest, ["src"])
            self.assertEqual(cached.stat().st_mtime_ns, stamp)
            self.assertFalse((dest / "extra").exists())
            path.write_bytes(b"a" * 131072 + b"b")
            os.utime(path, ns=(stamp, stamp))
            helpers["stage"](source, dest, ["src"])
            self.assertEqual(cached.read_bytes(), path.read_bytes())
            path.unlink()
            path.mkdir()
            helpers["stage"](source, dest, ["src"])
            self.assertTrue(cached.is_dir())
            path.rmdir()
            path.symlink_to(extra)
            with self.assertRaises(SystemExit):
                helpers["stage"](source, dest, ["src"])

    def test_executable_is_independent(self):
        with tempfile.TemporaryDirectory() as tmp:
            original, copy = Path(tmp) / "cache", Path(tmp) / "out"
            original.write_bytes(b"original")
            original.chmod(0o755)
            helpers["publish"](original, copy)
            self.assertTrue(os.access(copy, os.X_OK))
            self.assertFalse(original.samefile(copy))
            copy.write_bytes(b"modified")
            self.assertEqual(original.read_bytes(), b"original")

    def test_worktrees(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / "a", Path(tmp) / "b"
            sp.run(["git", "init", "-q", a], check=True)
            (a / "src").mkdir()
            (a / "Cargo.toml").write_text(
                '[package]\nname="probe"\nversion="0.1.0"\nedition="2021"\n'
            )
            (a / "src/main.rs").write_text(
                'mod value; fn main(){print!("{}",value::X)}'
            )
            sp.run(
                ["cargo", "+nightly", "generate-lockfile", "--offline"],
                cwd=a,
                check=True,
            )
            sp.run(["git", "add", "."], cwd=a, check=True)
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
                    "probe",
                ],
                cwd=a,
                check=True,
            )
            sp.run(["git", "worktree", "add", "-q", "--detach", b], cwd=a, check=True)

            def edit(tree, value):
                path = tree / "src/value.rs"
                path.write_text(f"pub const X:u8={value};")
                os.utime(path, (1700000000, 1700000000))

            def run(tree):
                sp.run([RUNNER, "build"], cwd=tree, check=True)
                return read(tree)

            def read(tree):
                return sp.check_output([tree / "target/fast-snapshot/debug/probe"])

            edit(a, 1)
            edit(b, 2)
            self.assertEqual(run(a), b"1")
            self.assertEqual(run(b), b"2")
            self.assertEqual(read(a), b"1")
            edit(a, 3)
            edit(b, 4)
            with ThreadPoolExecutor(2) as pool:
                self.assertEqual(list(pool.map(run, [a, b])), [b"3", b"4"])
            (a / "src/value.rs").unlink()
            failed = sp.run([RUNNER, "check"], cwd=a, capture_output=True, check=False)
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn(b"E0583", failed.stderr)
            self.assertEqual(read(b), b"4")


if __name__ == "__main__":
    unittest.main()
