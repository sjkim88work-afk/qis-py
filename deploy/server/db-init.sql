-- db 컨테이너가 처음 켜질 때 한 번: 서버 프로그램이 쓸 사용자 (DB 관리자가 아님) 와 빈 DB
\getenv app_password QIS_DB_PASSWORD
CREATE ROLE qis_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'app_password';
CREATE DATABASE qis OWNER qis_app;
