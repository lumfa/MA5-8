"""Живой сценарий четырёх сервисов на портах 8001–8004."""
import argparse
import json
import os
from pathlib import Path
from uuid import UUID, uuid4

import httpx

PASSWORD = os.getenv('DEMO_PASSWORD', 'DemoPassword123!')


def call(client, port, method, path, status, **kwargs):
    response = client.request(method, f'http://127.0.0.1:{port}{path}', **kwargs)
    assert response.status_code == status, (path, response.status_code, response.text)
    print(f'{method} :{port}{path} -> {status}')
    return response.json()


def login(client, email):
    result = call(client, 8001, 'POST', '/api/users/login', 200,
                  json={'email': email, 'password': PASSWORD})
    return {'Authorization': 'Bearer ' + result['access_token']}


def publish_courses(client):
    author = login(client, 'valeria@example.org')
    profile = call(client, 8001, 'GET', '/api/users/me', 200, headers=author)
    assert profile['role'] == 'author' and profile['confirmed']
    moderator = login(client, 'moderator@example.org')
    ids = []
    for title, price in [('Основы Python', '1990.00'), ('Вводный урок Python', '0.00')]:
        data = dict(title=title, description='Курс программирования',
                    syllabus='Типы данных и функции', price=price)
        course = call(client, 8002, 'POST', '/api/courses', 201, headers=author, json=data)
        cid = course['id']
        url = '/api/courses/' + cid
        assert course['status'] == 'draft'
        call(client, 8002, 'POST', url + '/publish', 403, headers=author)
        for action, actor, status in [('submit', author, 'pending_moderation'),
                                      ('publish', moderator, 'published')]:
            result = call(client, 8002, 'POST', url + '/' + action, 200, headers=actor)
            assert result['status'] == status
            print(cid, status)
        offset = 0
        while True:
            items = call(client, 8002, 'GET', f'/api/courses?limit=100&offset={offset}', 200)['items']
            if any(item['id'] == cid for item in items):
                break
            assert len(items) == 100, 'Курс отсутствует в каталоге'
            offset += 100
        ids.append(cid)
    print('PASS users + courses:', *ids)
    return ids


def purchase_courses(client, ids):
    moderator = login(client, 'moderator@example.org')
    email = f'student-{uuid4().hex[:12]}@example.org'
    account = call(client, 8001, 'POST', '/api/users/register', 201,
                   json={'email': email, 'name': 'Студент', 'password': PASSWORD})
    call(client, 8001, 'POST', '/api/users/confirm-email', 200,
         json={'token': account['demo_confirmation_token']})
    student = login(client, email)
    for basket, total, status in [(ids, '1990.00', 'awaiting_payment'), (ids[1:], '0.00', 'free')]:
        order = call(client, 8003, 'POST', '/api/orders', 201,
                     headers={**student, 'Idempotency-Key': uuid4().hex}, json={'course_ids': basket})
        oid = order['id']
        print(oid, order['total'], order['currency'], order['status'])
        assert (order['total'], order['currency'], order['status']) == (total, 'RUB', status)
        grant_url = '/api/access/orders/' + oid
        if status == 'awaiting_payment':
            call(client, 8004, 'POST', grant_url, 409, headers=student)
            paid = call(client, 8003, 'POST', '/api/orders/' + oid + '/demo-confirm', 200, headers=moderator)
            assert paid['status'] == 'paid'
        granted = call(client, 8004, 'POST', grant_url, 200, headers=student)
        assert set(granted['course_ids']) == set(basket)
    rights = call(client, 8004, 'GET', '/api/access', 200, headers=student)
    assert set(rights['course_ids']) == set(ids)
    print('PASS orders + access:', *ids)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--publish', type=Path, metavar='FILE', help='Сохранить ID двух опубликованных курсов')
    modes.add_argument('--purchase', type=Path, metavar='FILE', help='Купить два курса по ID из файла')
    args = parser.parse_args()
    with httpx.Client(timeout=10, trust_env=False) as client:
        for port in range(8001, 8005):
            call(client, port, 'GET', '/health', 200)
        if args.purchase:
            ids = json.loads(args.purchase.read_text(encoding='utf-8'))
            if not isinstance(ids, list) or len(ids) != 2 or len(set(ids)) != 2:
                parser.error('Нужны два разных ID из этапа --publish')
            purchase_courses(client, [str(UUID(cid)) for cid in ids])
        else:
            ids = publish_courses(client)
            if args.publish:
                args.publish.write_text(json.dumps(ids) + '\n', encoding='utf-8')
            else:
                purchase_courses(client, ids)


if __name__ == '__main__':
    main()
