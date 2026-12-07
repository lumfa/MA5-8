import uuid
from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from services import courses, users
from services.common import password_hash


@pytest.fixture
def users_app():
    app = users.create_app('sqlite:///:memory:', demo=True)
    with TestClient(app) as client:
        yield app, client


def account(client, email='student@example.org'):
    response = client.post('/api/users/register', json={'email': email, 'name': 'Студент',
                                                       'password': 'StrongPass123!'})
    assert response.status_code == 201
    return response.json()


def test_registration_confirmation_login(users_app):
    app, client = users_app
    result = account(client)
    login = {'email': 'student@example.org', 'password': 'StrongPass123!'}
    assert client.post('/api/users/login', json=login).status_code == 403
    code = {'token': result['demo_confirmation_token']}
    assert client.post('/api/users/confirm-email', json=code).status_code == 200
    assert client.post('/api/users/confirm-email', json=code).status_code == 400
    response = client.post('/api/users/login', json=login)
    assert response.status_code == 200
    headers = {'Authorization': 'Bearer ' + response.json()['access_token']}
    profile = client.get('/api/users/me', headers=headers)
    assert profile.json()['confirmed'] is True
    assert 'password_digest' not in profile.json()
    assert client.get('/api/users/' + result['user']['id'], headers=headers).status_code == 200
    assert client.get('/api/users/another', headers=headers).status_code == 403
    with app.state.sessions() as db:
        stored = db.get(users.User, result['user']['id'])
        assert stored.password_digest != login['password']
        assert stored.confirmation_digest is None


def test_registration_cannot_assign_role_and_duplicate_email(users_app):
    _, client = users_app
    account(client)
    assert client.post('/api/users/register', json={'email': 'STUDENT@example.org', 'name': 'Другой',
                                                   'password': 'StrongPass123!'}).status_code == 409
    assert client.post('/api/users/register', json={'email': 'admin@example.org', 'name': 'Чужой',
                                                   'password': 'StrongPass123!', 'role': 'moderator'}).status_code == 422
    assert client.get('/api/users/me').status_code == 401
    assert client.post('/api/users/login', json={'email': 'nobody@example.org', 'password': 'bad'}).status_code == 401


def test_expired_confirmation_and_blocked_session(users_app):
    app, client = users_app
    result = account(client)
    with app.state.sessions() as db:
        user = db.get(users.User, result['user']['id'])
        user.confirmation_expires = 0
        db.commit()
    assert client.post('/api/users/confirm-email', json={'token': result['demo_confirmation_token']}).status_code == 400
    with app.state.sessions() as db:
        user = db.get(users.User, result['user']['id'])
        user.confirmed = True
        db.commit()
    token = client.post('/api/users/login', json={'email': 'student@example.org', 'password': 'StrongPass123!'}).json()['access_token']
    with app.state.sessions() as db:
        user = db.get(users.User, result['user']['id'])
        user.blocked = True
        db.commit()
    assert client.get('/api/users/me', headers={'Authorization': 'Bearer '+token}).status_code == 401


@pytest.fixture
def course_app():
    app = courses.create_app('sqlite:///:memory:')
    actor = {'id': 'author-1', 'role': 'author', 'confirmed': True}
    app.dependency_overrides[courses.identity] = lambda: actor.copy()
    with TestClient(app) as client:
        yield app, client, actor
    app.dependency_overrides.clear()


COURSE = {'title': 'Основы Python', 'description': 'Практический курс программирования',
          'syllabus': 'Переменные, функции, классы', 'price': '1990.00'}


def test_course_lifecycle_and_access(course_app):
    _, client, actor = course_app
    response = client.post('/api/courses', json=COURSE)
    assert response.status_code == 201
    course_id = response.json()['id']
    assert client.get('/api/courses').json()['items'] == []
    assert client.get('/api/courses/'+course_id).status_code == 404
    actor.update(id='other-author')
    assert client.post(f'/api/courses/{course_id}/submit').status_code == 403
    actor.update(id='author-1')
    assert client.post(f'/api/courses/{course_id}/publish').status_code == 403
    assert client.post(f'/api/courses/{course_id}/submit').json()['status'] == 'pending_moderation'
    assert client.post(f'/api/courses/{course_id}/submit').status_code == 409
    actor.update(id='moderator-1', role='moderator')
    published = client.post(f'/api/courses/{course_id}/publish')
    assert published.status_code == 200
    assert published.json()['approved_by'] == 'moderator-1'
    assert client.post(f'/api/courses/{course_id}/publish').status_code == 409
    assert len(client.get('/api/courses').json()['items']) == 1
    assert client.get('/api/courses/'+course_id).json()['status'] == 'published'


def test_cannot_publish_draft_or_create_as_student(course_app):
    _, client, actor = course_app
    course_id = client.post('/api/courses', json=COURSE).json()['id']
    actor.update(role='moderator')
    assert client.post(f'/api/courses/{course_id}/publish').status_code == 409
    actor.update(role='student')
    assert client.post('/api/courses', json=COURSE).status_code == 403
    actor.update(role='author', confirmed=False)
    assert client.post('/api/courses', json=COURSE).status_code == 403


@pytest.mark.parametrize('bad', [{'price': '-1'}, {'price': '12.345'}, {'title': ''}, {'author_id': 'forged'}])
def test_course_validation(course_app, bad):
    _, client, _ = course_app
    assert client.post('/api/courses', json={**COURSE, **bad}).status_code == 422


def test_course_validation_zero_price(course_app):
    app, client, actor = course_app
    response = client.post('/api/courses', json={**COURSE, 'price': '0.00'})
    assert response.status_code == 201
    course_id = response.json()['id']
    with app.state.sessions() as db:
        assert db.get(courses.Course, course_id).price == Decimal('0.00')
    assert client.post(f'/api/courses/{course_id}/submit').status_code == 200
    actor.update(id='moderator-1', role='moderator')
    assert client.post(f'/api/courses/{course_id}/publish').status_code == 200
    assert client.get('/api/courses/'+course_id).json()['price'] == 0


def test_database_unique_email_and_rollback(users_app):
    app, client = users_app
    account(client)
    with app.state.sessions() as db:
        db.add(users.User(id=str(uuid.uuid4()), email='student@example.org', name='Дубликат',
                          password_digest=password_hash('StrongPass123!')))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
        assert len(db.scalars(select(users.User)).all()) == 1


def test_database_course_roundtrip(course_app):
    app, client, _ = course_app
    course_id = client.post('/api/courses', json=COURSE).json()['id']
    with app.state.sessions() as db:
        course = db.get(courses.Course, course_id)
        assert course.price == Decimal('1990.00')
        assert course.author_id == 'author-1'


def test_http_dependency_error_mapping(monkeypatch):
    class BrokenClient:
        def __init__(self, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def get(self, *args, **kwargs): raise httpx.ConnectError('unavailable')
    monkeypatch.setattr(courses.httpx, 'AsyncClient', BrokenClient)
    app = courses.create_app('sqlite:///:memory:')
    with TestClient(app) as client:
        assert client.post('/api/courses', json=COURSE).status_code == 401
        assert client.post('/api/courses', json=COURSE, headers={'Authorization': 'Bearer test'}).status_code == 503


def test_password_whitespace_is_preserved(users_app):
    _, client = users_app
    password = '  StrongPass123!  '
    result = client.post('/api/users/register', json={'email': 'spaces@example.org', 'name': ' Имя ',
                                                     'password': password})
    assert result.status_code == 201
    assert result.json()['user']['name'] == 'Имя'
    client.post('/api/users/confirm-email', json={'token': result.json()['demo_confirmation_token']})
    assert client.post('/api/users/login', json={'email': 'spaces@example.org', 'password': password}).status_code == 200
    assert client.post('/api/users/login', json={'email': 'spaces@example.org', 'password': password.strip()}).status_code == 401


def test_registration_without_mail_does_not_create_account():
    app = users.create_app('sqlite:///:memory:', demo=False)
    with TestClient(app) as client:
        response = client.post('/api/users/register', json={'email': 'student@example.org', 'name': 'Студент',
                                                           'password': 'StrongPass123!'})
        assert response.status_code == 503
        with app.state.sessions() as db:
            assert db.scalars(select(users.User)).all() == []
