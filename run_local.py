"""Запуск четырёх сервисов с постоянными SQLite-базами: python run_local.py."""
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.request


def main():
    root = Path(__file__).resolve().parent
    for port in range(8001, 8005):
        with socket.socket() as sock:
            if os.name != 'nt':
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(('127.0.0.1', port))
            except OSError:
                raise SystemExit(f'Порт {port} занят. Остановите прежний стенд и повторите запуск.')
    data = root / 'data'
    data.mkdir(exist_ok=True)
    env = {**os.environ, 'DEMO_MODE': '1',
           'DEMO_PASSWORD': os.getenv('DEMO_PASSWORD', 'DemoPassword123!'),
           'USERS_DATABASE_URL': 'sqlite:///' + (data / 'users.db').as_posix(),
           'COURSES_DATABASE_URL': 'sqlite:///' + (data / 'courses.db').as_posix(),
           'ORDERS_DATABASE_URL': 'sqlite:///' + (data / 'orders.db').as_posix(),
           'ACCESS_DATABASE_URL': 'sqlite:///' + (data / 'access.db').as_posix(),
           'USERS_URL': 'http://127.0.0.1:8001'}
    subprocess.run([sys.executable, '-m', 'services.seed'], cwd=root, env=env, check=True)
    processes = []
    try:
        for name, port in [('users', 8001), ('courses', 8002), ('orders', 8003), ('access', 8004)]:
            processes.append(subprocess.Popen([sys.executable, '-m', 'uvicorn',
                f'services.{name}:app', '--host', '127.0.0.1', '--port', str(port)], cwd=root, env=env))
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for port in range(8001, 8005):
            deadline = time.monotonic() + 30
            while True:
                if any(p.poll() is not None for p in processes):
                    raise RuntimeError('Один из сервисов завершился; см. сообщение выше.')
                try:
                    with opener.open(f'http://127.0.0.1:{port}/health', timeout=2) as response:
                        if response.status == 200:
                            break
                except OSError:
                    pass
                if time.monotonic() > deadline:
                    raise RuntimeError(f'Сервис на порту {port} не готов за 30 секунд.')
                time.sleep(0.2)
        print('Готово: http://127.0.0.1:8001/docs — http://127.0.0.1:8004/docs', flush=True)
        print('Остановка: Ctrl+C. Базы сохраняются в data/.', flush=True)
        while all(p.poll() is None for p in processes):
            time.sleep(0.5)
        raise RuntimeError('Один из сервисов неожиданно остановился.')
    except KeyboardInterrupt:
        pass
    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()
        for process in processes:
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


if __name__ == '__main__':
    main()
