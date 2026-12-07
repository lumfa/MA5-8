"""Изолированный запуск четырёх процессов с SQLite и настоящими HTTP-запросами."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
names = ('users', 'courses', 'orders', 'access')
with tempfile.TemporaryDirectory() as directory:
    env = {**os.environ, 'DEMO_MODE':'1', 'DEMO_PASSWORD':'DemoPassword123!'}
    for port,name in enumerate(names,8001):
        env[name.upper()+'_DATABASE_URL'] = 'sqlite:///'+str(Path(directory)/(name+'.db'))
        env[name.upper()+'_URL'] = f'http://127.0.0.1:{port}'
    subprocess.run([sys.executable,'-m','services.seed'],cwd=ROOT,env=env,check=True)
    processes = []
    try:
        for port,name in enumerate(names,8001):
            proc = subprocess.Popen([sys.executable,'-m','uvicorn',f'services.{name}:app','--port',str(port),'--log-level','warning'],cwd=ROOT,env=env)
            processes.append(proc)
            for _ in range(120):
                if proc.poll() is not None:
                    raise RuntimeError(f'{name} завершился')
                try:
                    with urllib.request.urlopen(f'http://127.0.0.1:{port}/health',timeout=1) as r:
                        assert r.status == 200
                    break
                except OSError:
                    time.sleep(.15)
            else:
                raise RuntimeError(f'{name} не готов')
        subprocess.run([sys.executable,'tests/check_compose.py'],cwd=ROOT,env=env,check=True)
    finally:
        for proc in processes:
            proc.terminate()
        for proc in processes:
            proc.wait(timeout=10)
