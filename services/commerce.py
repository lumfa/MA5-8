"""Общие инфраструктурные функции; каждая служба открывает собственную БД."""
import os
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException
from sqlalchemy import text
from services.common import database


def application(name, title, metadata, db_url):
    engine, sessions = database(db_url or os.getenv(name.upper() + '_DATABASE_URL', f'sqlite:///./{name}.db'))

    @asynccontextmanager
    async def lifespan(app):
        metadata.create_all(engine)
        yield
        engine.dispose()

    app = FastAPI(title=title, lifespan=lifespan)

    @app.get('/health')
    def health():
        with sessions() as db:
            db.execute(text('SELECT 1'))
        return {'status': 'ok', 'service': name}

    return app, sessions


async def read_resource(service, port, path, headers=None):
    url = os.getenv(service.upper() + '_URL', f'http://127.0.0.1:{port}') + path
    try:
        async with httpx.AsyncClient(timeout=4, trust_env=False) as client:
            response = await client.get(url, headers=headers)
    except httpx.RequestError:
        raise HTTPException(503, f'{service}: недоступен')
    if response.status_code in (401, 403, 404):
        raise HTTPException(response.status_code, f'{service}: ресурс недоступен')
    if response.status_code != 200:
        raise HTTPException(503, f'{service}: ошибка чтения')
    return response.json()
