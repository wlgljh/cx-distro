"""Run with replay.sh. Every case exercises the real collection CLI."""

import shutil
import subprocess
import sys
from pathlib import Path

from lab import Demo, art

OLD = ["cx-lab-app 1.0", "cx-lab-lib 1.0", "cx-lab-tag 1.0"]
NEW = ["cx-lab-app 2.0", "cx-lab-lib 2.0", "cx-lab-tag 1.0"]
TMP = Path("/tmp")


def checked(d, success=True, attempts=1):
    before = set(TMP.glob("cx-apt-*"))
    result = d.install("--recover")
    assert set(TMP.glob("cx-apt-*")) == before, "leftover staging directory"
    assert d.signatures == d.snapshot(), "shared index changed"
    assert not any((d.root / "var/cache/apt/archives").glob("*.deb"))
    assert "unsandboxed" not in result.stderr
    assert "127.0.0.1" not in result.stderr, result.stderr[:244]
    assert result.returncode == (0 if success else 2), (
        d.requests,
        (result.stdout + result.stderr)[-530:],
    )
    assert result.stderr.count("preparing archives") == attempts, (attempts, d.hits, result.stderr)
    return result


def scenario(name, effects, count, expect, start="old", now="old", invalid=False, packages=None):
    with Demo(start) as d:
        d.effects = list(effects)
        d.mode = now
        d.bad_all = invalid
        if packages:
            d.write(packages)
        r = checked(d, bool(expect), count)
        assert d.versions() == expect, (d.versions(), d.requests, r.stderr)
        if not expect:
            assert not (d.root / "var/lib/dpkg/status").read_bytes()
            assert not (d.home / ".cache/cx/apt-retry").exists()
        if name == "misspelled-name":
            assert not [f for f in d.hits if f.endswith(".deb")]
        if name in ("unauthorized", "forbidden"):
            assert "access denied" in r.stderr
        assert d.hits["InRelease"] <= 1
        if invalid:
            assert "index refresh failed" in r.stderr
        print("PASS", name, "attempts", count, "updates", d.hits["InRelease"], "installed", d.versions())


def upgrade():
    with Demo("both") as d:
        d.write("cx-lab-app@1.0, cx-lab-lib@1.0, cx-lab-tag")
        checked(d)
        assert d.versions() == OLD
        status = d.root / "var/lib/dpkg/status"
        before = status.read_bytes()
        d.write("cx-lab-app@2.0, cx-lab-lib@2.0, cx-lab-tag")
        d.effects = ["bad", "bad"]
        checked(d, False, 2)
        assert d.versions() == OLD and before == status.read_bytes()
        assert not d.effects
        checked(d)
        assert d.versions() == NEW
        print("PASS upgrade: rejected bad 2.0, kept 1.0 files and dpkg status, installed intact 2.0")


def cache():
    with Demo() as d:
        d.effects = [503]
        checked(d, True, 2)
        hint = (d.home / ".cache/cx/apt-retry").read_bytes()
        assert len(hint) == 32
    with Demo() as d:
        path = d.home / ".cache/cx/apt-retry"
        path.parent.mkdir(parents=True)
        path.write_bytes(hint)
        checked(d)
        downloads = [h for name, h in d.requests if name.endswith(".deb")]
        assert len(downloads) == 3 and all("no-cache" in h.lower() for h in downloads), d.requests
        print("PASS learned a cold transfer for the same plan")


def post_failure():
    with Demo() as d:
        d.effects = [503]
        log = d.tmp / "calls"
        with d.config.open("a") as config:
            config.write(f'DPkg::Post-Invoke {{ "echo attempted >> {log} && /bin/false"; }};\n')
        r = checked(d, False, 2)
        assert "dpkg --audit" in r.stderr and d.versions() == OLD
        assert log.read_text().splitlines() == ["attempted"]
        assert not (d.home / ".cache/cx/apt-retry").exists()
        print("PASS one failed post-install hook, no replay, no saved hint")


def no_op():
    with Demo() as d:
        checked(d)
        log = d.tmp / "success"
        with d.config.open("a") as config:
            config.write(f'APT::Install::Post-Invoke-Success {{ "echo success >> {log}"; }};\n')
        checked(d)
        assert log.read_text().splitlines() == ["success"]
        assert d.versions() == OLD
        print("PASS already installed, one success notification")


def precondition():
    with Demo() as d:
        with d.config.open("a") as config:
            config.write('APT::Install::Pre-Invoke { "/bin/false"; };\n')
        checked(d, False)
        assert not d.versions() and not [f for f in d.hits if f.endswith(".deb")]
        print("PASS failed install precondition blocked downloads and apply")


def conflict():
    with Demo("conflict") as d:
        d.write("cx-lab-blocker")
        checked(d)
        status = d.root / "var/lib/dpkg/status"
        before = status.read_bytes()
        d.write()
        checked(d, False)
        assert status.read_bytes() == before and d.versions() == ["cx-lab-blocker 1.0"]
        print("PASS conflicting installed package was not removed")


def local():
    with Demo() as d:
        temp = d.tmp / "local"
        shutil.copytree(art / "old", temp)
        for p in art.glob("*.deb"):
            shutil.copy(p, temp)
        (d.root / "etc/apt/sources.list").write_text(
            f"deb [signed-by={art}/testrepo.gpg] file:{temp}/ ./\n"
        )
        d.run("apt-get", "--error-on=any", "update", check=True)
        d.signatures = d.snapshot()
        r = checked(d, False)
        assert not d.versions() and "Local media" in r.stderr
        print("PASS local file source stopped before applying without staged archives")


cases = [
    ("healthy", [], 1, OLD),
    ("temporary-503", [503], 2, OLD),
    ("transient-corruption", ["bad"], 2, OLD),
    ("truncated", ["cut"], 2, OLD),
    ("missing-dependency", [], 2, OLD, "nodep", "old"),
    ("new-package", [], 2, OLD, "none", "old"),
    ("stale-index", [404], 2, NEW, "old", "new"),
    ("refresh-retry", [404, "bad"], 3, NEW, "old", "new"),
    ("retry-refresh", [503, 404], 3, NEW, "old", "new"),
    ("pinned-version", [], 2, NEW, "old", "new", False, "cx-lab-app@2.0, cx-lab-tag"),
    ("vanished-pin", [404], 2, [], "old", "new", False, "cx-lab-app@1.0, cx-lab-tag"),
    ("unauthorized", [401], 1, []),
    ("forbidden", [403], 1, []),
    ("persistent-503", [503, 503], 2, []),
    ("persistent-corruption", ["bad", "bad"], 2, []),
    ("persistent-404", [404, 404], 2, []),
    ("untrusted-refresh", [404], 1, [], "old", "new", True),
    ("misspelled-name", [], 2, [], "old", "old", False, "cx.lab.app"),
]
if __name__ == "__main__":
    print(
        Path("/etc/os-release").read_text().splitlines()[0],
        subprocess.check_output(["apt-get", "--version"], text=True).splitlines()[0],
        sys.version.split()[0],
    )
    for row in cases:
        scenario(*row)
    extra = [upgrade, cache, post_failure, conflict, local, no_op, precondition]
    for test in extra:
        test()
    print("passed", len(cases) + len(extra))
