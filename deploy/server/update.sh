#!/usr/bin/env bash
# 새 판으로 바꾸기 · 바로 앞의 판으로 돌아가기 (docs/서버_설치.md 8장). 폴더의 이름만 바꾸고, 지우는 것은 없음. 켜고 끄지도 않음.
#
#   sudo bash /opt/qis-new/deploy/server/update.sh        /opt/qis → /opt/qis-old-날짜, /opt/qis-new → /opt/qis (설정과 인증서를 가져감)
#   sudo bash /opt/qis/deploy/server/update.sh back       바로 앞의 판을 /opt/qis 로 (지금 설정을 가져감)
set -euo pipefail

S=deploy/server
now=$(date +%Y%m%d-%H%M%S)
die() { echo "바꾸지 않았습니다: $*" >&2; exit 1; }

# 아직 없는 이름
free() { local p=$1; while [ -e "$p" ]; do p=${p}x; done; echo "$p"; }

# 설정 하나를 $1 의 폴더에서 $2 의 폴더로. 다른 것이 이미 있으면 옆으로 옮겨 둠
carry() {
  [ -e "$1/$S/$3" ] || return 0
  if [ -e "$2/$S/$3" ]; then
    diff -rq "$1/$S/$3" "$2/$S/$3" >/dev/null && return 0
    mv "$2/$S/$3" "$(free "$2/$S/$3-$now")" || return 1
  fi
  cp -a "$1/$S/$3" "$2/$S/$3" && diff -rq "$1/$S/$3" "$2/$S/$3" >/dev/null
}

# 폴더 둘의 이름을 바꿈: 쓰던 것 $1 → $2, 쓸 것 $3 → $1. 하지 못하면 쓰던 것을 제자리에
swap() {
  if [ -e "$2" ]; then return 1; fi
  mv "$1" "$2" || return 1
  mv "$3" "$1" || { mv "$2" "$1"; return 1; }
}

# 두 이름을 바꾸는 사이에 꺼지면 $cur 가 없음 — 되돌릴 것을 먼저 말해 둠
hint() { echo "도중에 멈춰 $cur 가 없으면 이것만 하고 처음부터 다시 하세요: [ -e $cur ] || sudo mv $1 $cur"; }

# $cur 가 없음: 어느 폴더를 되돌릴지
lost() {
  local p=
  case "${here##*/}" in
    qis-bad-*) p=$here ;;
    *) if [ -f "$here/$S/.previous" ]; then p=$(cat "$here/$S/.previous"); fi ;;
  esac
  if [ -n "$p" ] && [ -d "$p/$S" ]; then
    die "$cur 가 없습니다. 이름을 바꾸다 멈춘 것이면 이것만 하고 처음부터 다시 하세요: [ -e $cur ] || sudo mv $p $cur"
  fi
  die "$cur 가 없습니다. $base 에서 이름의 날짜가 가장 새로운 qis-old-… 나 qis-bad-… 가 쓰던 폴더입니다 — 그 이름을 qis 로 바꾸고 다시 하세요"
}

update() {
  [ "$here" != "$cur" ] || die "새 판을 $base/qis-new 에 두고, 그 안의 update.sh 를 하세요"
  case "${here##*/}" in
    qis-old-*|qis-bad-*) die "${here##*/} 은 쓰다가 치워 둔 판입니다 — 새 판을 $base/qis-new 에 두고, 그 안의 update.sh 를 하세요" ;;
  esac
  [ -f "$cur/$S/.env" ] || die "쓰던 설정 $cur/$S/.env 가 없습니다"
  # .previous 의 폴더가 없으면: 이름을 바꾸다 꺼져 되돌린 뒤 다시 하는 것 — 이 스크립트가 넣어 둔 것이니 이어서 함
  if [ ! -f "$here/$S/.previous" ] || [ -e "$(cat "$here/$S/.previous")" ]; then
    for x in .env certs .previous; do
      [ ! -e "$here/$S/$x" ] || die "새 판의 폴더에 이미 $S/$x 가 있습니다 — 새로 받은 파일만 있는 폴더로 하세요"
    done
  fi
  # 설정의 DB 가 지금 돌고 있는 서버의 것인지
  want=$(sed -n 's/^[[:space:]]*QIS_DB_NAME=//p' "$cur/$S/.env" | tail -n 1 | sed 's/[[:space:]]#.*//' | tr -d "[:space:]\"'")          # 값 뒤의 # 설명은 뺌
  up=$(cd "$cur/$S" && docker compose ps --status running --services </dev/null) || die "docker compose 가 답하지 않습니다 (까닭은 위에)"
  if grep -qx app <<<"$up"; then
    run=$(cd "$cur/$S" && docker compose exec -T app printenv QIS_SERVER_DATA </dev/null | tr -d '\r') || die "돌고 있는 서버의 설정을 읽지 못했습니다 (까닭은 위에)"
  else
    run=
  fi
  if [ -z "$run" ]; then
    echo "알림: 서버가 꺼져 있어 설정의 DB (${want:-qis}) 가 쓰던 것인지 견주지 못했습니다"
  elif [ "$run" != "/data/${want:-qis}" ] && [ "${run##*/}" != "${want:-qis}" ]; then
    die "서버는 ${run##*/} 을 쓰는데 .env 의 QIS_DB_NAME 은 ${want:-qis} 입니다 — .env 를 먼저 고치세요"
  fi
  old=$(free "$base/qis-old-$now")
  undo() { rm -rf "$here/$S/.env" "$here/$S/certs" "$here/$S/.previous"; }           # 방금 이 스크립트가 넣은 것 (위에서 없던 것을 봄)
  if ! { carry "$cur" "$here" .env && carry "$cur" "$here" certs && echo "$old" > "$here/$S/.previous"; }; then
    undo
    die "설정을 복사하지 못했습니다"
  fi
  hint "$old"
  if ! swap "$cur" "$old" "$here"; then
    undo
    die "폴더의 이름을 바꾸지 못했습니다"
  fi
  echo "바꿨습니다. 쓰던 판: $old"
  echo "이어서: cd $cur/$S 를 하고 다시 만들어 켜세요 (안내 8장 4번)"
}

back() {
  [ "$here" = "$cur" ] || die "$cur/$S/update.sh 로 하세요"
  [ -f "$cur/$S/.previous" ] || die "바로 앞의 판을 모릅니다 (이미 돌아갔거나 업데이트한 적이 없음)"
  prev=$(cat "$cur/$S/.previous")
  [ -d "$prev/$S" ] || die "앞의 판의 폴더가 없습니다: $prev"
  if ! { carry "$cur" "$prev" .env && carry "$cur" "$prev" certs; }; then die "설정을 복사하지 못했습니다"; fi
  bad=$(free "$base/qis-bad-$now")
  hint "$bad"
  swap "$cur" "$bad" "$prev" || die "폴더의 이름을 바꾸지 못했습니다"
  [ ! -e "$cur/$S/.previous" ] || mv "$cur/$S/.previous" "$(free "$cur/$S/.previous-$now")"     # 한 번 더 해도 더 옛 판으로 가지 않게
  echo "앞의 판으로 돌아왔습니다. 켜지지 않던 판: $bad"
}

main() {
  here=$(cd "$(dirname "$0")/../.." && pwd -P)
  base=$(dirname "$here")
  cur=$base/qis
  case "${1:-}" in ""|back) [ -e "$cur" ] || lost ;; esac
  case "${1:-}" in
    "") update ;;
    back) back ;;
    *) die "모르는 말: $1" ;;
  esac
}
main "$@"; exit
