#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
image=${1:-cx-apt-check}
# Mount only the installer and the replay scripts. Neither can write to the checkout.
docker run --pull=never --rm --network none --read-only \
    --cap-drop=ALL --cap-add=CHOWN --cap-add=FOWNER --cap-add=DAC_OVERRIDE \
    --cap-add=SETUID --cap-add=SETGID --security-opt=no-new-privileges \
    --tmpfs /tmp:rw,nosuid,nodev,mode=1777,size=220m \
    --cpus=2 --memory=768m --pids-limit=160 \
    -v "$PWD/tools/collection_manager.py:/code/tools/collection_manager.py:ro" \
    -v "$PWD/qa_apt:/lab:ro" -e HOME=/tmp/user -e PYTHONUNBUFFERED=1 \
    --entrypoint sh "$image" -ec '
        umask 022
        mkdir /tmp/user
        python3 -B /lab/make_repo.py
        exec python3 -B /lab/verify.py
    '
