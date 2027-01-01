#!/usr/bin/env bash
# 서버의 이미지 파일 — 인터넷이 없는 장비에 넣을 것. 배포 파일을 풀어 거기서 만듦 (그 안의 것만으로 만들어지는지도 확인됨).
#
#   bash tools/pack_image.sh QIS-server.tar.gz qis-server-image.tar.gz
#
# 이 명령을 하는 장비의 CPU 용으로 만들어짐 (릴리스는 amd64). QIS_IMAGE: 이미지의 이름 — 비우면 compose.yaml 이 쓰는 이름
set -euo pipefail

IMAGE=${QIS_IMAGE:-qis-server}
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

tar -xpzf "$1" -C "$WORK" --strip-components=1
docker build --pull -t "$IMAGE" -f "$WORK/deploy/server/Dockerfile" "$WORK"
want=$(sed -n 's/^__version__ = "\([^"]*\)".*/\1/p' "$WORK/qis/__init__.py")
got=$(docker run --rm "$IMAGE" python -c 'import qis, qis_server; print(qis.__version__)')
if [ -z "$want" ] || [ "$want" != "$got" ]; then echo "이미지의 버전이 다름: $got (배포 파일은 $want)" >&2; exit 1; fi
docker save "$IMAGE" | gzip > "$2"
echo "$2: $got"
