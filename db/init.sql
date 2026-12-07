-- Только локальный учебный стенд. Каждому сервису — своя роль и база.
CREATE USER users_app WITH PASSWORD 'users_local_password';
CREATE USER courses_app WITH PASSWORD 'courses_local_password';
CREATE DATABASE users_db OWNER users_app;
CREATE DATABASE courses_db OWNER courses_app;
REVOKE CONNECT ON DATABASE users_db FROM PUBLIC;
REVOKE CONNECT ON DATABASE courses_db FROM PUBLIC;
GRANT CONNECT ON DATABASE users_db TO users_app;
GRANT CONNECT ON DATABASE courses_db TO courses_app;

CREATE USER orders_app WITH PASSWORD 'orders_local_password';
CREATE DATABASE orders_db OWNER orders_app;
REVOKE CONNECT ON DATABASE orders_db FROM PUBLIC;
GRANT CONNECT ON DATABASE orders_db TO orders_app;

CREATE USER access_app WITH PASSWORD 'access_local_password';
CREATE DATABASE access_db OWNER access_app;
REVOKE CONNECT ON DATABASE access_db FROM PUBLIC;
GRANT CONNECT ON DATABASE access_db TO access_app;
