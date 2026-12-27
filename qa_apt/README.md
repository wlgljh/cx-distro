# Replay APT collection failures

The [installer under test](https://github.com/wlgljh/cx-distro/blob/b3a839b6c334d35b7a4537b9e47ab03acd2edcfe/tools/collection_manager.py) is identical to the patch. This directory is separate review material. All 25 cases run the real CLI in a disposable container with APT and dpkg, including the deliberately unsuccessful cases.

## Run from this checkout

Use a Linux Docker engine. Only building an image needs network access. If you already have a Debian or Ubuntu image with Python 3.10+, PyYAML, apt, dpkg and GnuPG (including gpg-agent), supply its local tag to `replay.sh` and skip the build.

```sh
docker build --build-arg BASE=debian:bookworm-slim -t cx-apt-check - < qa_apt/Dockerfile
sh qa_apt/replay.sh cx-apt-check
```

An assertion failure stops the run. Successful output ends in `passed 25`.
The image can also be built with `BASE=ubuntu:24.04` or `BASE=debian:trixie-slim`.
The Dockerfile is a convenience recipe. The logs below used local images with the tools already available.

| System (amd64) | APT | Python | Cases | Log |
| --- | --- | --- | --- | --- |
| Debian 12 | 2.6.2 | 3.12.16 | 25 | [bookworm](bookworm.txt) |
| Ubuntu 24.04 | 2.8.4 | 3.12.3 | 25 | [noble](noble.txt) |
| Debian 13 | 3.0.4 | 3.12.16 | 25 | [trixie](trixie.txt) |

Ubuntu ran the complete launcher. The two Debian images reused a copy of the generated signed repository with the same `verify.py`. The signatures are short-lived. Each replay generates a new test key inside the container.

## What to inspect

- [make_repo.py](make_repo.py) builds six dummy packages containing only text, with two versions, a dependency and a conflict. It creates signed indexes representing different repository states.
- [lab.py](lab.py) serves the repository on loopback, injects failures, and gives each case a private APT configuration, dpkg root and collection registry. The launcher has no external network and mounts only the installer and tests read-only.
- [verify.py](verify.py) checks files installed, attempt counts, cleanup and shared index hashes. It checks fresh HTTP requests after a learned retry. It also exercises a wrong pin, a misspelled dotted name, a denied precondition, a failing post-install hook and an install with nothing left to do.
- In the upgrade case, version 1.0 remains installed after two bad downloads of version 2.0. The test checks the dpkg status file byte for byte before trying the intact upgrade. In the post-hook case, files have already changed and there is exactly one hook call. Recovery ends before dpkg.

No installer ISO or external package repository is needed during a test. For the unprivileged unit tests, run `python3 -m unittest discover -s tests -p 'test_collection*.py'` from the repository root.
