"""Build artificial, script-free .debs and sign short-lived repository metadata.
For use in an offline, disposable container through replay.sh only.
"""

import datetime as dt
import email.utils
import hashlib
import os
import subprocess
import tempfile
from pathlib import Path

if not Path("/.dockerenv").exists() or os.access("/", os.W_OK):
    raise SystemExit("Use replay.sh in a read-only Docker container")
out = Path("/tmp/cx-fixtures")
out.mkdir(mode=0o755)


def call(args, env=None):
    subprocess.run(args, env=env, check=True, capture_output=True, timeout=15)


def package(work, name, ver, deps=None, conflict=None):
    build = work / f"{name}-{ver}"
    (build / "DEBIAN").mkdir(parents=True)
    (build / "usr/share/cx-lab").mkdir(parents=True)
    (build / "usr/share/cx-lab" / name).write_text(f"{name} {ver}\n")
    target = f"{name}_{ver}_all.deb"
    control = f"Package: {name}\nVersion: {ver}\nArchitecture: all\nMaintainer: CX Lab <example@example.invalid>\nDescription: Inert test data\n"
    if deps:
        control += f"Depends: {deps}\n"
    if conflict:
        control += f"Conflicts: {conflict}\n"
    (build / "DEBIAN" / "control").write_text(control)
    call(["dpkg-deb", "--build", "--root-owner-group", str(build), str(out / target)])
    raw = (out / target).read_bytes()
    return (
        control
        + f"Filename: ./{target}\nSize: {len(raw)}\nSHA256: {hashlib.sha256(raw).hexdigest()}\n\n"
    )


with tempfile.TemporaryDirectory(prefix="cx-repo-") as temp:
    root = Path(temp)
    home = root / "gpg"
    home.mkdir(mode=0o700)
    env = {"PATH": "/usr/bin:/bin", "GNUPGHOME": str(home), "HOME": temp, "LANG": "C"}

    def sign(*arg):
        try:
            call(
                [
                    "gpg",
                    "--homedir",
                    str(home),
                    "--batch",
                    "--no-options",
                    "--yes",
                    "--pinentry-mode",
                    "loopback",
                    "--passphrase",
                    "",
                    *arg,
                ],
                env,
            )
        except subprocess.CalledProcessError as exc:
            print(exc.stderr.decode()[-200:])
            raise

    try:
        sign("--quick-generate-key", "CX lab test <repo@example.invalid>", "ed25519", "sign", "1d")
        sign("--output", str(out / "testrepo.gpg"), "--export")
        lib1 = package(root, "cx-lab-lib", "1.0", None)
        lib2 = package(root, "cx-lab-lib", "2.0", None)
        app1 = package(root, "cx-lab-app", "1.0", "cx-lab-lib (>= 1.0)")
        app2 = package(root, "cx-lab-app", "2.0", "cx-lab-lib (>= 2.0)")
        tagged = package(root, "cx-lab-app", "1.0+", "cx-lab-lib (>= 1.0)")
        compiler = package(root, "cx-lab-g++", "1.0")
        tag = package(root, "cx-lab-tag", "1.0", None)
        blocker = package(root, "cx-lab-blocker", "1.0", conflict="cx-lab-tag")
        for idx, content in {
            "conflict": lib1 + app1 + tag + blocker,
            "old": lib1 + app1 + tag,
            "new": lib2 + app2 + tag,
            "nodep": app1 + tag,
            "stale_dep": app2 + lib1 + tag,
            "punctuation": app1 + tagged + compiler + lib1 + tag,
            "none": tag,
            "both": lib1 + lib2 + app1 + app2 + tag,
        }.items():
            folder = out / idx
            folder.mkdir(exist_ok=True)
            (folder / "Packages").write_bytes(content.encode())
            rel = (
                "Origin: CX local test\nLabel: CX lab\nArchitectures: "
                + subprocess.check_output(["dpkg", "--print-architecture"], text=True).strip()
                + " all\nDate: "
                + email.utils.format_datetime(dt.datetime.now(dt.timezone.utc), usegmt=True)
                + "\nSHA256:\n "
                + hashlib.sha256(content.encode()).hexdigest()
                + " "
                + str(len(content))
                + " Packages\n"
            )
            (folder / "Release").write_text(rel)
            sign("--output", str(folder / "InRelease"), "--clearsign", str(folder / "Release"))
    finally:
        subprocess.run(["gpgconf", "--homedir", str(home), "--kill", "gpg-agent"], env=env, check=False)
print(
    "Signed fixture",
    sum(f.is_file() for f in out.rglob("*")),
    "files. No production keys or installed files used.",
)
