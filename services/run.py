"""Общий запуск контейнера, включая PORT в Serverless Containers."""
import os
import uvicorn


def main():
    service = os.getenv('SERVICE', 'users')
    if service not in ('users', 'courses', 'orders', 'access'):
        raise SystemExit('SERVICE должен быть users/courses/orders/access')
    if os.getenv('REQUIRE_POSTGRES') == '1':
        url = os.getenv(service.upper() + '_DATABASE_URL', '')
        if not url.startswith('postgresql+psycopg://'):
            raise SystemExit('Для облачного запуска требуется внешняя PostgreSQL')
    uvicorn.run(f'services.{service}:app', host='0.0.0.0', port=int(os.getenv('PORT', '8000')))


if __name__ == '__main__':
    main()
