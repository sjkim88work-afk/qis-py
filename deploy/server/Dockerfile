# QIS 서버 이미지. 저장소의 맨 위 폴더에서 만듦 (compose.yaml 의 build). 넣는 파일은 /.dockerignore 가 정함
FROM python:3.12-slim-bookworm

# pg_dump · pg_restore 는 DB (compose.yaml 의 postgres:16) 와 같은 판이어야 함 — 데비안에는 없어서 PostgreSQL 이 직접 내는 곳에서 받음
ADD --chmod=644 https://www.postgresql.org/media/keys/ACCC4CF8.asc /usr/share/keyrings/postgresql.asc
RUN echo "deb [signed-by=/usr/share/keyrings/postgresql.asc] https://apt.postgresql.org/pub/repos/apt bookworm-pgdg main" > /etc/apt/sources.list.d/pgdg.list \
 && apt-get update -q \
 && apt-get install -y -q --no-install-recommends postgresql-client-16 \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements-server.txt ./
RUN pip install --no-cache-dir --root-user-action=ignore -r requirements-server.txt
COPY qis ./qis
COPY qis_server ./qis_server

# 관리자 권한이 없는 사용자로 돎. 백업 폴더 (서버 장비의 폴더) 의 주인도 이 번호여야 함 — docs/서버_설치.md
RUN useradd --uid 10001 --user-group --no-create-home --shell /usr/sbin/nologin qis \
 && install -d -o qis -g qis /data /data/qis /backup
USER 10001:10001
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONIOENCODING=utf-8 TZ=Asia/Seoul

HEALTHCHECK --interval=10s --timeout=10s --start-period=330s --retries=6 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=8)"]
CMD ["python", "-m", "qis_server", "serve", "--host", "0.0.0.0", "--port", "8000", "--wait-db", "300"]
