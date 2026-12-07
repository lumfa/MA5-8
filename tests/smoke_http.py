"""Запуск двух настоящих HTTP-процессов, изолированные SQLite-базы во временном каталоге."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

import httpx


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def run():
    root = Path(__file__).resolve().parents[1]
    processes = []
    with tempfile.TemporaryDirectory(prefix='courses-smoke-') as folder:
        users_port, courses_port = free_port(), free_port()
        while courses_port == users_port:
            courses_port = free_port()
        env = {**os.environ, 'USERS_DATABASE_URL': f'sqlite:///{folder}/users.db',
               'COURSES_DATABASE_URL': f'sqlite:///{folder}/courses.db', 'DEMO_MODE': '1',
               'DEMO_PASSWORD': 'DemoPassword123!', 'USERS_URL': f'http://127.0.0.1:{users_port}'}
        subprocess.run([sys.executable, '-m', 'services.seed'], cwd=root, env=env, check=True)
        log_path = Path(folder) / 'server.log'
        with log_path.open('w') as log:
            try:
                for module, port in [('users', users_port), ('courses', courses_port)]:
                    processes.append(subprocess.Popen([sys.executable, '-m', 'uvicorn',
                        f'services.{module}:app', '--host', '127.0.0.1', '--port', str(port)],
                        cwd=root, env=env, stdout=log, stderr=log))
                with httpx.Client(timeout=5, trust_env=False) as client:
                    for port in (users_port, courses_port):
                        deadline = time.monotonic() + 20
                        while True:
                            try:
                                if client.get(f'http://127.0.0.1:{port}/health').status_code == 200:
                                    break
                            except httpx.RequestError:
                                pass
                            if time.monotonic() > deadline:
                                raise RuntimeError('Сервис не запустился')
                            time.sleep(0.1)
                    users_url, courses_url = f'http://127.0.0.1:{users_port}', f'http://127.0.0.1:{courses_port}'
                    def login(email):
                        response = client.post(users_url+'/api/users/login', json={
                            'email': email, 'password': 'DemoPassword123!'})
                        assert response.status_code == 200, response.text
                        return {'Authorization': 'Bearer '+response.json()['access_token']}
                    author, other, moderator = map(login, ['valeria@example.org', 'maxim@example.org', 'moderator@example.org'])
                    response = client.post(courses_url+'/api/courses', headers=author, json={
                        'title': 'Основы Python', 'description': 'Практический курс для начинающих',
                        'syllabus': 'Переменные, функции и классы', 'price': '1990.00'})
                    assert response.status_code == 201, response.text
                    course_id = response.json()['id']
                    url = courses_url+'/api/courses/'+course_id
                    assert client.get(url).status_code == 404
                    assert client.get(url, headers=author).status_code == 200
                    assert client.get(url, headers=other).status_code == 404
                    assert client.post(url+'/submit', headers=other).status_code == 403
                    assert client.post(url+'/publish', headers=author).status_code == 403
                    assert client.post(url+'/submit', headers=author).status_code == 200
                    assert client.post(url+'/publish', headers=moderator).status_code == 200
                    assert client.get(url).json()['status'] == 'published'
                    assert len(client.get(courses_url+'/api/courses').json()['items']) == 1
                    processes[0].terminate()
                    processes[0].wait(timeout=10)
                    response = client.post(courses_url+'/api/courses', headers=author, json={
                        'title': 'Основы Java', 'description': 'Ещё один учебный курс',
                        'syllabus': 'Классы и коллекции Java', 'price': '2500.00'})
                    assert response.status_code == 503, response.text
                    print(json.dumps({'result': 'PASS', 'transport': 'real HTTP, two uvicorn processes',
                                      'database': 'two isolated SQLite databases',
                                      'checks': ['author identity over HTTP', 'private draft visibility',
                                                 'foreign author denied', 'moderator publication',
                                                 'public catalog', 'users outage -> 503']}, ensure_ascii=False, indent=2))
            except Exception:
                log.flush()
                print(log_path.read_text(), file=sys.stderr)
                raise
            finally:
                for process in processes:
                    if process.poll() is None:
                        process.terminate()
                        try:
                            process.wait(timeout=10)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait()


if __name__ == '__main__':
    run()
