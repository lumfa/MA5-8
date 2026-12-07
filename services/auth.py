import os
import httpx
from fastapi import Header, HTTPException

async def identity(authorization: str | None = Header(default=None)):
    if not authorization:
        raise HTTPException(401, 'Требуется Bearer token')
    try:
        async with httpx.AsyncClient(timeout=3.0, trust_env=False) as client:
            response = await client.get(os.getenv('USERS_URL', 'http://localhost:8001') + '/api/users/me',
                                        headers={'Authorization': authorization})
    except httpx.RequestError:
        raise HTTPException(503, 'Сервис пользователей недоступен')
    if response.status_code in (401, 403):
        raise HTTPException(response.status_code, 'Авторизация отклонена')
    if response.status_code != 200:
        raise HTTPException(503, 'Ошибка сервиса пользователей')
    try:
        user = response.json()
        if not isinstance(user, dict) or not all(k in user for k in ('id', 'role', 'confirmed')):
            raise ValueError()
        if not isinstance(user['id'], str) or not isinstance(user['confirmed'], bool):
            raise ValueError()
        return user
    except (ValueError, TypeError):
        raise HTTPException(503, 'Некорректный ответ сервиса пользователей')


