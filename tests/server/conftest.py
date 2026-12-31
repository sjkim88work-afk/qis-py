"""PostgreSQL 시험 준비 — 환경변수 QIS_TEST_PG_URL (시험용 DB 의 주소) 이 있을 때만. 없으면 건너뜀.

시험마다 제 스키마 (빈 DB 와 같음) 를 만들고 그것만 지움 — 나눠 돌려도 (-n auto) 서로 섞이지 않음.
"""
import os
import uuid

import pytest

PG_URL = os.environ.get("QIS_TEST_PG_URL", "")


@pytest.fixture()
def pg_url():
    """빈 스키마 하나를 가리키는 주소."""
    if not PG_URL:
        pytest.skip("QIS_TEST_PG_URL 이 없음")
    import psycopg
    name = "t_" + uuid.uuid4().hex[:16]
    with psycopg.connect(PG_URL, autocommit=True) as c:
        c.execute(f"CREATE SCHEMA {name}")
    try:
        yield f"{PG_URL}{'&' if '?' in PG_URL else '?'}options=-csearch_path%3D{name}"
    finally:
        with psycopg.connect(PG_URL, autocommit=True) as c:
            c.execute(f"DROP SCHEMA {name} CASCADE")


@pytest.fixture()
def pg(pg_url):
    """빈 스키마에 연 PostgresDB."""
    from qis_server.pg import PostgresDB
    db = PostgresDB(pg_url)
    yield db
    db.close()
