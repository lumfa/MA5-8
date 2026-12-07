from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from services import access, orders
from services.auth import identity


@pytest.fixture
def shop(monkeypatch, tmp_path):
    actor = {'id': 'student', 'role': 'student', 'confirmed': True}
    prices = {}
    async def catalog(service, port, path):
        return {'price': prices[path.split('/')[-1]]}
    monkeypatch.setattr(orders, 'read_resource', catalog)
    monkeypatch.setenv('DEMO_MODE', '1')
    orders_app = orders.create_app(f'sqlite:///{tmp_path}/orders.db')
    access_app = access.create_app(f'sqlite:///{tmp_path}/access.db')
    for app in (orders_app, access_app):
        app.dependency_overrides[identity] = lambda: actor
    with TestClient(orders_app) as oc, TestClient(access_app, headers={'Authorization': 'Bearer local'}) as ac:
        async def lookup(service, port, path, headers):
            from fastapi import HTTPException
            response = oc.get(path)
            if response.is_error:
                raise HTTPException(response.status_code, 'Заказ недоступен')
            return response.json()
        monkeypatch.setattr(access, 'read_resource', lookup)
        yield oc, ac, actor, prices


@pytest.mark.parametrize('price,initial', [('0.00','free'), ('123.45','awaiting_payment')])
def test_basket_to_access(shop, price, initial):
    oc, ac, actor, prices = shop
    ids = [str(uuid4()), str(uuid4())]
    prices.update(dict.fromkeys(ids, price))
    headers = {'Idempotency-Key': 'basket01'}
    def checkout(items):
        return oc.post('/api/orders', json={'course_ids': items}, headers=headers)
    r = checkout(ids)
    assert r.status_code == 201
    order = r.json()
    assert order['status'] == initial
    assert order['total'] == ('0.00' if initial == 'free' else '246.90')
    prices[ids[0]] = '3900.00'
    assert checkout(ids[::-1]).json() == order
    assert checkout(ids[:1]).status_code == 409
    url = '/api/access/orders/' + order['id']
    actor['id'] = 'another'
    assert ac.post(url).status_code == 404
    actor['id'] = 'student'
    if initial != 'free':
        assert ac.post(url).status_code == 409
        pay = '/api/orders/' + order['id'] + '/demo-confirm'
        assert oc.post(pay).status_code == 403
        actor['role'] = 'moderator'
        assert oc.post(pay).json()['status'] == 'paid'
        actor['role'] = 'student'
    assert ac.post(url).status_code == 200
    assert ac.post(url).status_code == 200
    assert ac.get('/api/access').json()['course_ids'] == sorted(ids)


def test_variants():
    from pr5.lab import variant_delay
    assert variant_delay(1, 'a.b.') == 2
    assert variant_delay(2, 'курс') == 4
    assert 1 <= variant_delay(3, 'курс') <= 5
    assert variant_delay(4, '2') == 2
    with pytest.raises(ValueError):
        variant_delay(4, 'нет')
