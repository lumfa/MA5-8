"""Воспроизводимые проверки. --full требует запущенный Docker Engine."""
import argparse
import os
from pathlib import Path
import subprocess
import sys


def run(*args, env=None):
    print('+ ' + ' '.join(args), flush=True)
    subprocess.run(args, check=True, env=env)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--full', action='store_true', help='Сборка Docker, PostgreSQL, RabbitMQ')
    args = parser.parse_args()
    os.chdir(Path(__file__).resolve().parent)
    run(sys.executable, '-m', 'pip', 'check')
    run(sys.executable, '-m', 'pytest', 'tests', 'pr5/test_lab.py', '-q')
    run(sys.executable, 'tests/smoke_http.py')
    run(sys.executable, 'tests/smoke_four.py')
    if args.full:
        run('docker', 'compose', 'up', '-d', '--build', '--wait')
        run('docker', 'compose', 'exec', '-T', '-e', 'DEMO_PASSWORD=DemoPassword123!',
            'users-service', 'python', '-m', 'services.seed')
        run(sys.executable, 'tests/check_compose.py')
        run('docker', 'compose', '-f', 'compose.pr5.yaml', 'up', '-d', '--wait')
        run(sys.executable, '-m', 'pytest', 'pr5/test_broker_live.py', '-v',
            env={**os.environ, 'RUN_RABBITMQ_TESTS': '1'})
        print('PASS: все проверки, включая Docker/PostgreSQL/RabbitMQ.')
        print('Стенд оставлен запущенным; остановка описана в README.md.')
    else:
        print('PASS: локальные проверки. Для контейнеров и брокера: python verify.py --full')


if __name__ == '__main__':
    main()
