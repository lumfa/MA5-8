#!/bin/sh
# Запускать для выделенного учебного стенда с Docker Compose и доступом по SSH.
set -eu
if [ "$#" -ne 1 ]; then
    echo "Использование: sh deploy/verify-ssh.sh SSH_ALIAS" >&2
    exit 2
fi
target=$1
cd "$(dirname "$0")/.."
server_dir=$(ssh -o BatchMode=yes "$target" 'mktemp -d "$HOME/ma58-run.XXXXXXXX"')
archive=$(mktemp)
trap 'rm -f "$archive"' EXIT
COPYFILE_DISABLE=1 tar --exclude=__pycache__ -czf "$archive" .dockerignore Dockerfile requirements.txt requirements-verified.txt compose.yaml db services tests/check_compose.py
ssh "$target" "tar -xzf - -C '$server_dir'" < "$archive"
ssh "$target" "cd '$server_dir' && sh -se" <<'REMOTE'
echo "SSH: $(hostname), $(uname -sm)"
docker compose version
docker compose up -d --build --wait
docker compose exec -T -e DEMO_PASSWORD=DemoPassword123! users-service python -m services.seed
docker compose ps --format 'table {{.Service}}\t{{.Health}}\t{{.Ports}}'
image=$(docker compose images -q users-service)
run_demo() {
    docker run --rm --network host --user "$(id -u):$(id -g)" -v "$PWD:/demo" -w /demo \
        --entrypoint python "$image" tests/check_compose.py "$@"
}
echo "Задворная В. Д. | Пользователи и курсы"
run_demo --publish /demo/course-ids.json
echo "Цибизов М. А. | Заказы и доступ"
run_demo --purchase /demo/course-ids.json
echo "Внутренние HTTP-запросы к профилю, карточке курса и заказу:"
docker compose logs --no-color --no-log-prefix users-service | grep 'GET /api/users/me ' | tail -1
docker compose logs --no-color --no-log-prefix courses-service | grep 'GET /api/courses/' | tail -1
docker compose logs --no-color --no-log-prefix orders-service | grep 'GET /api/orders/' | tail -1
REMOTE
