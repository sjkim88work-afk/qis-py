-- db 컨테이너가 처음 켜질 때 한 번: 서버 프로그램이 쓸 사용자 (DB 관리자가 아님) 와 빈 DB.
-- 다시 돌려도 됨 (docs/서버_설치.md 9장) — 이미 있는 것은 그대로 둠
\getenv app_password QIS_DB_PASSWORD
SET log_min_error_statement = panic;    -- 실패해도 비밀번호가 든 문장을 로그에 남기지 않게
SELECT NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'qis_app') AS no_role, NOT EXISTS (SELECT FROM pg_database WHERE datname = 'qis') AS no_db \gset
\if :no_role
CREATE ROLE qis_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'app_password';
\endif
\if :no_db
CREATE DATABASE qis OWNER qis_app;
\endif
