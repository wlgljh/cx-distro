"""Local signed repositories with replaceable stale indexes. Docker only."""

import collections
import contextlib
import hashlib
import http.server
import os
import subprocess
import sys
import tempfile
import threading
import urllib.parse
from pathlib import Path

if (
    not __debug__
    or not Path("/.dockerenv").exists()
    or os.access("/", os.W_OK)
    or os.environ.get("HOME") != "/tmp/user"
):
    raise SystemExit("Use replay.sh with the read-only container and assertions enabled")
art = Path("/tmp/cx-fixtures")
source = Path("/code/tools/collection_manager.py")


class Demo:
    """Run real APT and dpkg against a new empty root and a signed loopback source."""

    def __init__(self, begin="old"):
        self.begin = begin
        self.requests = []
        self.hits = collections.Counter()
        self.effects = []
        self.tag_effects = []
        self.bad_all = False

    def __enter__(self):
        self.stack = contextlib.ExitStack()
        self.tmp = Path(self.stack.enter_context(tempfile.TemporaryDirectory(prefix="cx-apt-")))
        self.tmp.chmod(0o755)
        self.root = root = self.tmp / "root"
        for p in (
            "etc/apt/parts",
            "etc/apt/sources.list.d",
            "etc/apt/trusted.gpg.d",
            "etc/apt/preferences.d",
            "var/lib/apt/lists/partial",
            "var/lib/dpkg",
            "var/cache/apt/archives/partial",
            "var/log/apt",
            "home",
            "store",
            "run",
        ):
            (root / p).mkdir(parents=True, exist_ok=True)
        (root / "var/lib/dpkg/status").touch()
        self.mode = self.begin
        this = self

        class App(http.server.BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

            def do_GET(self):
                name = Path(urllib.parse.unquote(urllib.parse.urlsplit(self.path).path)).name
                this.hits[name] += 1
                this.requests.append((name, self.headers.get("Cache-Control", "")))
                file = (
                    art / this.mode / name
                    if name in ("Packages", "InRelease", "Release")
                    else art / name
                )
                if not file.is_file():
                    self.send_error(404)
                    return
                data = file.read_bytes()
                if name in ("Packages", "InRelease") and this.bad_all:
                    data = b"x" + data[1:]
                if name.startswith("cx-lab-tag") and name.endswith(".deb") and this.tag_effects:
                    failure = this.tag_effects.pop(0)
                    if failure:
                        self.send_error(failure)
                        return
                if name.startswith("cx-lab-lib") and name.endswith(".deb") and this.effects:
                    effect = this.effects.pop(0)
                    if effect == "bad":
                        data = data[:-1] + bytes([data[-1] ^ 1])
                    if effect == "cut":
                        data = data[: len(data) // 2]
                    if effect in (404, 503, 401, 403, 500, 502):
                        self.send_error(effect)
                        return
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), App)
        self.thread = t = threading.Thread(
            target=server.serve_forever, kwargs=dict(poll_interval=0.03), daemon=True
        )
        t.start()
        port = server.server_port
        self.stack.callback(t.join)
        self.stack.callback(server.server_close)
        self.stack.callback(server.shutdown)
        (root / "etc/apt/sources.list").write_text(
            f"deb [signed-by={art}/testrepo.gpg] http://127.0.0.1:{port}/ ./\n"
        )
        self.config = self.tmp / "apt.conf"
        self.config.write_text(f'''
Dir::Etc "{root}/etc/apt";
Dir::Etc::Parts "{root}/etc/apt/parts";
Dir::Etc::main "{root}/etc/apt/base.conf";
Dir::State "{root}/var/lib/apt";
Dir::State::status "{root}/var/lib/dpkg/status";
Dir::State::lists "{root}/var/lib/apt/lists";
Dir::Cache "{root}/var/cache/apt";
Dir::Log "{root}/var/log/apt";
Dir::Log::Terminal "{root}/var/log/apt/term.log";
Dir::Log::History "{root}/var/log/apt/history.log";
Dir::Log::Planner "{root}/var/log/apt/planner.log";
Dir::Bin::dpkg "/usr/bin/dpkg";
DPkg::Options {{ "--root={root}"; "--log={root}/var/log/dpkg.log"; }};
DPkg::Use-Pty "false";
Acquire::Languages "none";
Acquire::Retries "0";
''')
        self.env = dict(
            os.environ,
            APT_CONFIG=str(self.config),
            HOME=str(root / "home"),
            DEBIAN_FRONTEND="noninteractive",
            LC_ALL="C",
        )
        self.home = root / "home"
        self.store = root / "store"
        self.cm = [sys.executable, "-B", str(source), "--store", str(self.store)]
        self.run("apt-get", "--error-on=any", "update", check=True)
        self.signatures = self.snapshot()
        self.write()
        self.hits.clear()
        return self

    def snapshot(self):
        return sorted(
            (b.name, hashlib.sha256(b.read_bytes()).hexdigest())
            for b in (self.root / "var/lib/apt/lists").glob("*")
            if b.is_file()
        )

    def write(self, packages="cx-lab-app, cx-lab-tag"):
        y = self.tmp / "case.yaml"
        y.write_text('collection: lab\nversion: "1.0.0"\npackages: [' + packages + "]\n")
        self.run(*self.cm, "import", str(y), "--replace", check=True)

    def install(self, *args):
        return self.run(*self.cm, "install", "lab", "-y", *args)

    def versions(self):
        return sorted(
            f.read_text().strip() for f in (self.root / "usr/share/cx-lab").glob("*") if f.is_file()
        )

    def run(self, *args, check=False, answer=None):
        cp = subprocess.run(
            args, env=self.env, input=answer, text=True, capture_output=True, timeout=20, cwd=self.tmp
        )
        if check and cp.returncode:
            print((cp.stdout + cp.stderr)[-1540:])
            raise ValueError(args[:2])
        return cp

    def __exit__(self, *ex):
        self.stack.close()
