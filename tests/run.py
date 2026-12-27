"""Check the packaged extension against the source and run isolated Blender tests."""

import argparse
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "gizmo_navigator"


def unpack(destination):
    manifest = (SOURCE / "blender_manifest.toml").read_text(encoding="utf8")
    version = re.search(r'^version\s*=\s*"([^"]+)"', manifest, re.M)[1]
    archive = ROOT / f"GizmoNavigator-{version}.zip"
    files = {path.relative_to(SOURCE).as_posix(): path
             for path in SOURCE.rglob("*") if path.suffix in (".py", ".toml")}
    with ZipFile(archive) as package:
        if sorted(package.namelist()) != sorted(files):
            raise ValueError("Package and source file lists differ")
        for name, source in files.items():
            if package.read(name) != source.read_bytes():
                raise ValueError(f"Source mismatch in {name}")
        package.extractall(destination)
    print(f"PASS {archive.name} ({len(files)} files)", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blender", default="blender", help="Blender executable")
    parser.add_argument("--ui", action="store_true", help="Run only the interactive mouse test")
    args = parser.parse_args()
    tests = Path(__file__).resolve().parent
    cases = [tests / "mouse_ui.py"] if args.ui else sorted(
        path for path in tests.glob("*.py") if path.name not in {"run.py", "mouse_ui.py"})
    flags = ["--enable-event-simulate", "-p", "10", "10", "1100", "800"] if args.ui else ["-b"]
    with TemporaryDirectory(prefix="gizmo-tests-") as tmp:
        base = Path(tmp)
        ext = base / "extensions"
        unpack(ext / "user_default" / SOURCE.name)
        for case in cases:
            config = base / case.stem
            config.mkdir()
            env = dict(os.environ, BLENDER_USER_EXTENSIONS=str(ext),
                       BLENDER_USER_CONFIG=str(config), BLENDER_USER_SCRIPTS=str(base / "scripts"))
            result = subprocess.run(
                [args.blender, "--factory-startup", *flags, "--python-exit-code", "1",
                 "--python", str(case)], env=env, cwd=tmp, timeout=120,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf8", errors="replace")
            if result.returncode or not re.search(r"^PASS\b", result.stdout, re.M):
                print(result.stdout)
                raise SystemExit(f"FAIL {case.name}")
            print(f"PASS {case.name}", flush=True)


if __name__ == "__main__":
    main()
