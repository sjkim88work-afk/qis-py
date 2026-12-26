# QIS 품질정보시스템 — 파이썬판 (qis-py)

QIS v6.x(`qis-desktop`)를 **PySide6(Qt) 파이썬 프로그램**으로 다시 만드는 저장소입니다. 화면 모양(청록 테마 · 좌측 메뉴 · 현장 도구 모양)과 데이터(`qis.db`)는 v6 과 같습니다.

- 계획: [docs/재작성_계획.md](docs/재작성_계획.md)
- 지금 단계: **0단계 — 뼈대** (창 · 메뉴 · 테마 · v6 데이터 읽기 · 설치 파일)
- 완성 전까지는 v6.1 을 계속 씁니다. 이 프로그램은 0단계에서 **v6 데이터를 읽기만** 합니다.

## 실행 (소스)

```
pip install -r requirements.txt
python -m qis                          v6 과 같은 데이터 폴더를 엶
python -m qis --data 폴더               다른 데이터 폴더
python -m qis --selftest 결과.json      창을 띄우지 않고 점검 (빌드 확인용)
python -m qis --shot 폴더               각 화면을 그림으로 저장
```

| PC | 데이터 폴더 (v6 과 같음) |
|---|---|
| 맥 | `~/Library/Application Support/QIS` |
| 윈도우 | `%LOCALAPPDATA%\QIS` |

- 데이터 폴더에 `qis.db` 가 없으면 (새 컴퓨터) **기존 데이터 가져오기** · **새로 시작** 을 고르는 창이 나옵니다. 가져올 때는 쓰던 컴퓨터에서 QIS 를 끄고 데이터 폴더를 통째로 복사해 온 뒤 그 안의 `qis.db` 를 고릅니다 (사진 · 첨부는 옆의 `files` 폴더에서 함께 가져옴).
- v6 과 같은 잠금 파일(`qis.lock`)을 씁니다. 그래서 v6.1 과 이 프로그램을 **동시에** 열 수 없습니다. 하나를 닫고 다른 하나를 여세요.
- v6 보다 새 스키마의 데이터는 열지 않습니다.

## 함께 쓰기 (공유 폴더)

회사 네트워크의 공유 폴더에 `qis.db` 를 두고 여러 PC 가 함께 씁니다. 서버 프로그램은 없습니다. 하지 않으면 예전처럼 혼자 씁니다.

1. 공유 폴더에 빈 폴더를 만들고, QIS 를 쓸 사람에게만 접근 권한을 줍니다. 조회만 하는 사람에게도 쓰기 권한이 있어야 합니다.
2. 지금 데이터가 있는 PC: 설정 › 함께 쓰기 › 공유 폴더로 옮기기. 데이터를 복사하고, 이 PC 의 계정이 첫 관리자가 됩니다. 원본은 이 PC 에 남습니다.
3. 다른 PC: 첫 실행 창이나 설정 › 함께 쓰기에서 같은 폴더에 연결합니다.
4. 관리자가 설정 › 함께 쓰기에서 새 계정을 승인하고 권한 (작성자 · 조회 · 관리자) 을 정합니다.

- 사용자는 PC 에 로그인한 계정으로 구분합니다 (비밀번호 없음). 한 계정을 여럿이 쓰면 구분할 수 없습니다.
- 다른 사람이 먼저 고친 기록은 덮어쓰지 않고 알립니다.
- 권한은 QIS 안에서만 지켜집니다. 데이터 파일은 폴더 접근 권한으로 지켜야 합니다.
- 모든 PC 가 같은 판의 QIS 를 써야 합니다. v7.0.0-beta.22 와 그 전 판으로 공유 폴더의 파일을 열지 마세요.

## 조회 API

프로그램이 켜져 있는 동안 같은 PC에서 `http://127.0.0.1:8080/api/v1` 로 불량 · NCR · PPM 을 읽을 수 있습니다 (읽기 전용, v6.1 과 같음). 엑셀 · Power BI · Claude 의 QIS 확장(주간 회의 자료)이 씁니다. 자세히: [docs/API_v1.md](docs/API_v1.md)

## 구조

```
qis/
  __main__.py      실행 · 점검 명령
  paths.py         데이터 폴더 · DB 위치 (v6 과 같은 규칙)
  lock.py          단일 실행 잠금 (v6 과 같은 qis.lock)
  db.py            qis.db 읽기 (0단계는 읽기 전용)
  domain/          업무 규칙 — 1단계에서 v6 JavaScript 규칙을 옮김 (심각도 · NCR 상태 · 지연 · FAR · 진행 현황)
  ui/
    theme.py       색 · 글꼴 토큰과 스타일 (v6 :root 값)
    widgets.py     공통 부품 (패널 · 도구 줄 · 숫자)
    main_window.py 좌측 메뉴 + 본문
    pages/         화면별
packaging/         PyInstaller 묶음 설정
tests/             시험 (fixtures/sample_v6.json = v6 시험 데이터)
```

## 시험

```
pip install -r requirements-dev.txt
QT_QPA_PLATFORM=offscreen python -m pytest -q
```

CI: PR · main 마다 시험(우분투) + 윈도우 빌드 · 실행 점검. main 에서는 맥 빌드도 함.

## 저작권

© 2026 kimseonjung — [LICENSE](LICENSE) · 오픈소스 고지: [NOTICE](NOTICE)
