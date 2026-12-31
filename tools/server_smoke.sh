#!/usr/bin/env bash
# 서버 설치 점검 — 릴리스에 올리는 것과 같은 파일 (tools/pack_server.py · pack_image.sh) 을 만들어 그것으로 켜고, PC 처럼 저장하고, 백업하고, 되살려 견줌. CI 의 container 작업이 돌림.
# 따로 떼어 돎: 이름 (qis-smoke) · 포트 · 볼륨 · 설정이 진짜 서버와 달라 같은 장비에서 돌려도 진짜 데이터를 건드리지 않음. 끝나면 제 것만 지움.
#
#   bash tools/server_smoke.sh          (Docker 와 Python 3.12 가 있어야 함)
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
WORK=$(mktemp -d)
SRC="$WORK/src"                                                 # 배포 파일을 푼 곳
PORT=${QIS_SMOKE_PORT:-8443}
export QIS_IMAGE=qis-server-smoke
# 이 셸에 남아 있는 진짜 서버의 설정이 끼어들지 않게
unset QIS_HOST QIS_TLS QIS_RULES QIS_DB_NAME QIS_PORT QIS_SUBNET QIS_BACKUP_DIR QIS_DB_PASSWORD QIS_DB_ADMIN_PASSWORD

secret() { python3 -c 'import secrets; print(secrets.token_hex(24))'; }
dc() { docker compose -p qis-smoke --env-file "$WORK/env" -f "$SRC/deploy/server/compose.yaml" "$@"; }
say() { printf '\n=== %s\n' "$*"; }
die() { echo "실패: $*" >&2; exit 1; }
sql() { dc exec -T db psql -U postgres -v ON_ERROR_STOP=1 -tAc "$2" "$1"; }

# 저절로 하는 백업과 겹치면 끝나기를 기다렸다가 다시
backup() {
  for _ in $(seq 120); do
    if dc exec -T app python -m qis_server backup 2> "$WORK/said"; then return; fi
    grep -qF "다른 백업을 하는 중" "$WORK/said" || break
    sleep 1
  done
  cat "$WORK/said" >&2
  die "백업하지 못함"
}

# 로그에 비밀번호가 없는지
leaks() {
  dc logs --no-color > "$WORK/log" 2>&1
  for pw in "$DB_PW" "$ADMIN_PW" "$PW1" "$PW2"; do
    if grep -qF "$pw" "$WORK/log"; then die "로그에 비밀번호가 있음"; fi
  done
}

finish() {
  code=$?
  if [ "$code" != 0 ]; then
    say "실패한 때의 상태"
    dc ps -a || true
    dc logs --no-color --tail 200 || true
  fi
  dc down -v --remove-orphans >/dev/null 2>&1 || true
  docker run --rm -u 0 -v "$WORK:/work" "$QIS_IMAGE" sh -c 'rm -rf /work/backup' >/dev/null 2>&1 || true      # 주인이 10001 인 폴더
  docker image rm "$QIS_IMAGE" >/dev/null 2>&1 || true
  rm -rf "$WORK"
  exit "$code"
}
trap finish EXIT

# 배포 파일을 안내대로 풂
unpack() { mkdir -p "$1" && tar -xpzf "$WORK/QIS-server.tar.gz" -C "$1" --strip-components=1; }

say "0. 배포 파일"
python3 "$ROOT/tools/pack_server.py" "$WORK/QIS-server.tar.gz"
unpack "$SRC"

say "1. 설정이 비어 있으면 켜지 않음"
mkdir "$WORK/backup"
DB_PW=$(secret); ADMIN_PW=$(secret)
{
  echo "QIS_HOST=localhost"
  echo "QIS_BACKUP_DIR=$WORK/backup"
  echo "QIS_DB_PASSWORD=$DB_PW"
  echo "QIS_DB_ADMIN_PASSWORD=$ADMIN_PW"
  echo "QIS_PORT=$PORT"
  echo "QIS_SUBNET=172.30.78.0/28"
} > "$WORK/full"
for name in QIS_HOST QIS_BACKUP_DIR QIS_DB_PASSWORD QIS_DB_ADMIN_PASSWORD; do
  sed "s|^$name=.*|$name=|" "$WORK/full" > "$WORK/env"
  if dc config -q 2> "$WORK/said"; then die "$name 이 비어 있는데 받아들임"; fi
  grep -q "$name" "$WORK/said" || die "$name 이 비었다고 알리지 않음"
done
cp "$SRC/deploy/server/.env.example" "$WORK/env"
if dc config -q 2>/dev/null; then die "견본 그대로인데 받아들임"; fi
cp "$WORK/full" "$WORK/env"
dc config -q

say "2. 이미지 — 파일로 저장했다가 넣은 것"
bash "$ROOT/tools/pack_image.sh" "$WORK/QIS-server.tar.gz" "$WORK/qis-server-image.tar.gz"
docker image rm "$QIS_IMAGE" >/dev/null
docker load < "$WORK/qis-server-image.tar.gz"
rm "$WORK/qis-server-image.tar.gz"
docker run --rm -i "$QIS_IMAGE" sh -eu <<'IN'
test "$(id -u)" = 10001
python --version | grep -F "Python 3.12."
pg_dump --version | grep -F ") 16."
pg_restore --version | grep -F ") 16."
test "$(date +%z)" = +0900
test "$(ls /app | sort | tr '\n' ' ')" = "qis qis_server requirements-server.txt "
for x in ui remote resources; do test ! -e "/app/qis/$x"; done
test -z "$(find / -xdev \( -name '.env*' -o -name 'qis.db' \) -not -path '/proc/*' 2>/dev/null)"
if python -c 'import PySide6' 2>/dev/null; then exit 1; fi
if touch /app/x 2>/dev/null; then exit 1; fi
IN

# 빌린 장비에서만 — 이 장비의 PostgreSQL · Caddy 이미지를 지웠다가 넣음
if [ "${CI:-}" = true ]; then
  say "2-1. 인터넷이 없는 장비 (안내 12장 2번의 명령 그대로) — PostgreSQL · Caddy 도 파일로 저장했다가 넣은 것"
  python3 - "$ROOT/docs/서버_설치.md" > "$WORK/base.sh" <<'IN'
import re, sys
guide = open(sys.argv[1], encoding="utf-8").read()
(cmd,) = [x for x in re.findall(r"^ *```\n(.*?)^ *```", guide, re.M | re.S) if "docker save" in x]
print(cmd)
IN
  mkdir "$WORK/base"
  (cd "$WORK/base" && bash -e "$WORK/base.sh")
  docker image rm postgres:16-bookworm caddy:2 >/dev/null
  docker load < "$WORK/base/qis-base-images.tar.gz"
  for x in postgres:16-bookworm caddy:2; do
    test "$(docker image inspect -f '{{.Os}}/{{.Architecture}}' "$x")" = linux/amd64 || die "$x 가 amd64 가 아님"
  done
  rm -r "$WORK/base"
fi

say "3. 켜기 (백업 폴더의 주인은 10001)"
docker run --rm -u 0 -v "$WORK/backup:/b" "$QIS_IMAGE" chown 10001:10001 /b
pull=(); if [ "${CI:-}" = true ]; then pull=(--pull never); fi                  # 넣은 것만으로 켜지는지
dc up -d --wait --wait-timeout 300 --no-build ${pull[@]+"${pull[@]}"}

say "4. HTTPS — Caddy 의 뿌리 인증서로 확인"
health() { curl -fsS --cacert "$WORK/ca.crt" --retry 60 --retry-delay 2 --retry-all-errors --max-time 10 "https://localhost:$PORT/api/health"; }
for _ in $(seq 30); do
  dc cp web:/data/caddy/pki/authorities/local/root.crt "$WORK/ca.crt" 2>/dev/null && break
  sleep 1
done
health | tee "$WORK/health"
grep -q '"ok":true' "$WORK/health"
VERSION=$(sed -n 's/^__version__ = "\([^"]*\)".*/\1/p' "$ROOT/qis/__init__.py")
grep -qF "\"version\":\"$VERSION\"" "$WORK/health" || die "서버의 버전이 $VERSION 이 아님"
if curl -s -o /dev/null --max-time 10 "https://localhost:$PORT/api/health"; then die "모르는 인증서인데 믿음"; fi

say "5. 밖으로 연 포트는 하나, 프로그램은 관리자 권한이 없음"
open=$(docker ps --filter label=com.docker.compose.project=qis-smoke --format '{{.Ports}}' | tr ',' '\n' | grep -F -- '->' | sed 's/.*:\([0-9]*\)->.*/\1/' | sort -u)
test "$open" = "$PORT" || die "열린 포트: $open"
test "$(dc exec -T app id -u)" = 10001
# 읽는 사이 끝난 프로세스는 넘어감
dc exec -T app sh -c 'cat /proc/[0-9]*/status 2>/dev/null || true' | awk '/^Uid:/ { n++; if ($2 != 10001) bad = 1 } END { exit bad || !n }' || die "10001 이 아닌 프로세스가 있음"
test "$(sql qis "SELECT rolsuper OR rolcreatedb OR rolcreaterole FROM pg_roles WHERE rolname='qis_app'")" = f
test "$(sql qis "SELECT pg_encoding_to_char(encoding) || ' ' || datcollate FROM pg_database WHERE datname='qis'")" = "UTF8 C"
# 저장하다 끊긴 제 연결을 끝낼 수 있어야 함 (qis_server/pg.py)
dc exec -T app python - <<'IN'
import os
import psycopg
url = os.environ["QIS_SERVER_DB_URL"]
a, b = (psycopg.connect(url, autocommit=True) for _ in range(2))
pid = a.execute("SELECT pg_backend_pid()").fetchone()[0]
assert b.execute("SELECT pg_terminate_backend(%s, 5000)", (pid,)).fetchone()[0]
try:
    a.execute("SELECT 1")
except psycopg.OperationalError:
    print("제 연결을 끝낼 수 있음")
else:
    raise SystemExit("끝낸 연결이 살아 있음")
finally:
    a.close()
    b.close()
IN

say "6. 첫 관리자 → 로그인 → 첨부가 있는 저장 → 백업"
PW1=$(secret); PW2=$(secret)
echo "$PW1" | dc exec -T app python -m qis_server useradd smoke-admin "점검 관리자" --role admin --stdin
export QIS_SMOKE_URL="https://localhost:$PORT" QIS_SMOKE_CA="$WORK/ca.crt" QIS_SMOKE_PW1="$PW1" QIS_SMOKE_PW2="$PW2" QIS_SMOKE_STATE="$WORK/state.json"
NAME=$(python3 "$ROOT/tools/server_smoke.py" save)
echo "백업: $NAME"
# 서버는 PC 의 주소를 적어야 함 (QIS_SERVER_PROXIES) — web 컨테이너의 주소가 아니라
WEB=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$(dc ps -q web)")
test "$(sql qis "SELECT COUNT(*) FROM audit WHERE action='login' AND ip IS NOT NULL AND ip <> '$WEB'")" -gt 0 || die "PC 의 주소가 이력에 없음"
test "$(sql qis "SELECT COUNT(*) FROM audit WHERE ip = '$WEB'")" = 0 || die "PC 의 주소 대신 web 의 주소를 적음"
backup

say "7. 장비를 다시 켠 것처럼 한꺼번에 다시 시작"
docker restart $(dc ps -q) >/dev/null
health >/dev/null
python3 "$ROOT/tools/server_smoke.py" same

say "8. 쓰는 DB 로는 되살리지 않음"
if dc run --rm -T app python -m qis_server restore "/backup/$NAME" 2> "$WORK/said"; then die "쓰는 DB 에 되살림"; fi
grep -F "비어 있지 않습니다" "$WORK/said"
python3 "$ROOT/tools/server_smoke.py" same

say "9. 빈 둘째 DB 로 되살려 견줌 (docs/서버_설치.md 의 순서)"
dc stop web app
dc exec -T db createdb -U postgres -O qis_app qis2
echo "QIS_DB_NAME=qis2" >> "$WORK/env"
dc run --rm -T app python -m qis_server restore "/backup/$NAME"
rows="SELECT md5(string_agg(t::text, '|' ORDER BY coll, id)) FROM records t"
LAST=$(sql qis2 "SELECT MAX(id) FROM audit")                    # 마지막 줄은 되살렸다는 이력
log="SELECT count(*) || md5(string_agg(t::text, '|' ORDER BY id)) FROM audit t WHERE id < $LAST"
test "$(sql qis "$rows")" = "$(sql qis2 "$rows")" || die "기록이 다름"
test "$(sql qis "$log")" = "$(sql qis2 "$log")" || die "변경 이력이 다름"
dc run --rm -T app diff -r /data/qis/files /data/qis2/files
dc up -d --wait --wait-timeout 300
health >/dev/null
python3 "$ROOT/tools/server_smoke.py" restored

say "9-1. 옛 DB 로는 켜지지 않고, 옛것만 지울 수 있음"
old=(-e QIS_SERVER_DB_URL=postgresql://qis_app@db:5432/qis -e QIS_SERVER_DATA=/data/qis)
if timeout 120 docker compose -p qis-smoke --env-file "$WORK/env" -f "$SRC/deploy/server/compose.yaml" run --rm -T "${old[@]}" app python -m qis_server serve 2> "$WORK/said"; then
  die "옛 DB 로 켜짐"
fi
grep -F "마지막으로 쓴 DB 는 qis2" "$WORK/said"
if echo qis2 | dc exec -T app python -m qis_server removeold qis2 2> "$WORK/said"; then die "쓰는 데이터를 지움"; fi
grep -F "지금 쓰는" "$WORK/said"
echo qis | dc exec -T app python -m qis_server removeold qis
test "$(sql postgres "SELECT string_agg(datname, ' ') FROM pg_database WHERE datname LIKE 'qis%'")" = qis2
dc exec -T app sh -c 'test ! -e /data/qis && test -d /data/qis2/files'

say "9-2. 새 판으로 바꾸고 되돌림 (안내 8장) — 임시 폴더의 사본 둘로"
leaks                                                           # 컨테이너를 새로 만들면 앞의 로그가 없어짐
copy() {
  unpack "$WORK/opt/$1"
  echo "$1" > "$WORK/opt/$1/V"
}
export COMPOSE_PROJECT_NAME=qis-smoke                           # update.sh 와 안내의 명령이 진짜 서버 (qis) 를 보지 않게
S="$WORK/opt/qis/deploy/server"
version() {                                                     # 지금 폴더의 판 · 도는 컨테이너가 그 폴더의 것인지 · 데이터
  test "$(cat "$WORK/opt/qis/V")" = "$1" || die "$1 이 아님"
  test "$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project.working_dir"}}' "$(dc ps -q app)")" = "$S" || die "다른 폴더로 켜짐"
  test "$(dc exec -T app printenv QIS_SERVER_DATA)" = /data/qis2
  health | grep -F '"ok":true' >/dev/null
  python3 "$ROOT/tools/server_smoke.py" kept
}
copy qis
copy qis-new
cp "$WORK/env" "$S/.env"
mkdir "$S/certs"
(cd "$S" && docker compose up -d --wait --wait-timeout 300 --force-recreate)
version qis
bash "$WORK/opt/qis-new/deploy/server/update.sh" | tee "$WORK/said"
if grep -qF "꺼져 있어" "$WORK/said"; then die "켜진 서버를 꺼졌다고 함"; fi
cmp "$WORK/env" "$S/.env"
(cd "$S" && docker compose pull db web && docker compose build --pull app && docker compose up -d --wait --wait-timeout 300 --force-recreate)
version qis-new
bash "$S/update.sh" back
(cd "$S" && docker compose up -d --build --wait --wait-timeout 300 --force-recreate)
version qis
unset COMPOSE_PROJECT_NAME

say "10. 큰 저장 하나와 메모리 (알아 두려는 것 — 기준은 없음)"
python3 "$ROOT/tools/server_smoke.py" big
dc exec -T app sh -c 'echo "app 컨테이너 최대: $(($(cat /sys/fs/cgroup/memory.peak 2>/dev/null || echo 0) / 1048576))MiB (파일 캐시 포함)"; { grep -h VmHWM /proc/[0-9]*/status 2>/dev/null || true; } | sort -k2 -n | tail -1'

say "11. 멈추면 하던 일을 마치고 끝남"
dc stop app
test "$(docker inspect -f '{{.State.ExitCode}}' "$(dc ps -aq app)")" = 0 || die "app 이 스스로 끝나지 않음"

say "12. DB 의 상태 검사는 서버 프로그램의 사용자가 들어갈 수 있는지 봄"
probe=()
while IFS= read -r x; do probe+=("$x"); done < <(docker inspect -f '{{range .Config.Healthcheck.Test}}{{println .}}{{end}}' "$(dc ps -q db)" | sed '/^$/d; 1d')
dc exec -T db "${probe[@]}" >/dev/null
sql postgres "ALTER ROLE qis_app NOLOGIN" >/dev/null
if dc exec -T db "${probe[@]}" >/dev/null 2>&1; then die "들어갈 수 없는데 정상이라고 함"; fi

say "13. 로그에 비밀번호가 없음"
leaks

say "모두 확인함"
