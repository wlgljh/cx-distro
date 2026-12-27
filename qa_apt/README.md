# Replay APT collection failures

The [installer under test](https://github.com/wlgljh/cx-distro/blob/94349465ad7956f9c4830ede4ddc67a09c0f1045/tools/collection_manager.py) is identical to the patch. This directory is separate review material. All 34 cases run the real CLI in a disposable container with APT and dpkg, including the deliberately unsuccessful cases.

## Run from this checkout

Use a Linux Docker engine. Only building an image needs network access. If you already have a Debian or Ubuntu image with Python 3.10+, PyYAML, apt, dpkg and GnuPG (including gpg-agent), supply its local tag to `replay.sh` and skip the build.

```sh
docker build --build-arg BASE=debian:bookworm-slim -t cx-apt-check - < qa_apt/Dockerfile
sh qa_apt/replay.sh cx-apt-check
```

An assertion failure stops the run. Successful output ends in `passed 34`.
The image can also be built with `BASE=ubuntu:24.04` or `BASE=debian:trixie-slim`.
The Dockerfile is a convenience recipe. The logs below used local images with the tools already available.

| System (amd64) | APT | Python | Cases | Log |
| --- | --- | --- | --- | --- |
| Debian 12 | 2.6.2 | 3.12.16 | 34 | [bookworm](bookworm.txt) |
| Ubuntu 24.04 | 2.8.4 | 3.12.3 | 34 | [noble](noble.txt) |
| Debian 13 | 3.0.4 | 3.12.16 | 34 | [trixie](trixie.txt) |

Ubuntu ran the complete launcher. The two Debian images reused a copy of the generated signed repository with the same `verify.py`. The signatures are short-lived. Each replay generates a new test key inside the container.

## What to inspect

- [make_repo.py](make_repo.py) builds eight dummy packages containing only text, including a literal plus in a version, a name ending in two plus signs, a dependency and a conflict. It creates signed indexes representing different repository states.
- [lab.py](lab.py) serves the repository on loopback, injects failures, and gives each case a private APT configuration, dpkg root and collection registry. The launcher has no external network and mounts only the installer and tests read-only.
- [verify.py](verify.py) checks files installed, attempt counts, cleanup and shared index hashes. It checks fresh HTTP requests after a learned retry. It also exercises a wrong pin, a misspelled dotted name, a denied precondition, a failing post-install hook and an install with nothing left to do.
- The extra cases after review exercise an app that needs library 2.0 with only 1.0 in the stale index, mixed 404 and hash failures, and literal names and versions ending in `+`. With only `1.0` present, requesting `1.0+` must fetch no archives. A separate index has both versions, and the test checks the installed payload.
- A downgrade and a change to a held package each run three ways. Unattended mode fails before download. Declining the final APT prompt keeps the files and dpkg status unchanged. Accepting the prompt installs the requested version.
- In the upgrade case, version 1.0 remains installed after two bad downloads of version 2.0. The test checks the dpkg status file byte for byte before trying the intact upgrade. In the post-hook case, files have already changed and there is exactly one hook call. Recovery ends before dpkg.

No installer ISO or external package repository is needed during a test. For the unprivileged unit tests, run `python3 -m unittest discover -s tests -p 'test_collection*.py'` from the repository root.
