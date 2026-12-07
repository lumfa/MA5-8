"""users-service: пять бизнес-маршрутов и технический /health."""
import os
import secrets
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from sqlalchemy import Boolean, Float, String, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from services.common import database, password_hash, password_matches, token_hash


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = 'users'
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    name: Mapped[str] = mapped_column(String(100))
    password_digest: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(20), default='student')
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    blocked: Mapped[bool] = mapped_column(Boolean, default=False)
    confirmation_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    confirmation_expires: Mapped[float] = mapped_column(Float, default=0)


class LoginSession(Base):
    __tablename__ = 'sessions'
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    expires: Mapped[float] = mapped_column(Float)


class Register(BaseModel):
    model_config = ConfigDict(extra='forbid')
    email: EmailStr
    name: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=10, max_length=128)

    @field_validator('name')
    @classmethod
    def clean_name(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('Имя не должно быть пустым')
        return value


class Login(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class Confirmation(BaseModel):
    token: str = Field(min_length=20, max_length=200)


class Profile(BaseModel):
    id: str
    email: EmailStr
    name: str
    role: str
    confirmed: bool


class RegistrationResult(BaseModel):
    user: Profile
    confirmation_delivery: str
    demo_confirmation_token: str


class SessionToken(BaseModel):
    access_token: str
    token_type: str
    expires_in: int


class ConfirmationResult(BaseModel):
    confirmed: bool


def public(user):
    return {'id': user.id, 'email': user.email, 'name': user.name,
            'role': user.role, 'confirmed': user.confirmed}


def create_app(db_url=None, demo=None):
    engine, sessions = database(db_url or os.getenv('USERS_DATABASE_URL', 'sqlite:///./users.db'))
    demo_mode = os.getenv('DEMO_MODE') == '1' if demo is None else demo

    @asynccontextmanager
    async def lifespan(app):
        Base.metadata.create_all(engine)
        yield
        engine.dispose()

    app = FastAPI(title='Платформа курсов — пользователи', version='1.0.0', lifespan=lifespan)
    app.state.sessions = sessions
    app.state.engine = engine
    bearer = HTTPBearer(auto_error=False)

    def current_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
        if credentials is None:
            raise HTTPException(401, 'Требуется Bearer token')
        with sessions() as db:
            session = db.get(LoginSession, token_hash(credentials.credentials))
            user = db.get(User, session.user_id) if session and session.expires > time.time() else None
            if not user or user.blocked:
                raise HTTPException(401, 'Сессия недействительна')
            return user

    @app.get('/health', tags=['Технические'])
    def health():
        with sessions() as db:
            db.execute(text('SELECT 1'))
        return {'status': 'ok', 'service': 'users-service'}

    @app.post('/api/users/register', status_code=201, tags=['Пользователи'], response_model=RegistrationResult)
    def register(data: Register):
        if not demo_mode:
            raise HTTPException(503, 'Почтовый адаптер не настроен; для учебного стенда включите DEMO_MODE=1')
        token = secrets.token_urlsafe(32)
        user = User(id=str(uuid.uuid4()), email=str(data.email).lower(), name=data.name,
                    password_digest=password_hash(data.password), role='student', confirmed=False,
                    confirmation_digest=token_hash(token), confirmation_expires=time.time() + 86400)
        with sessions() as db:
            db.add(user)
            try:
                db.commit()
            except IntegrityError:
                db.rollback()
                raise HTTPException(409, 'Адрес уже зарегистрирован')
        result = {'user': public(user), 'confirmation_delivery': 'demo' if demo_mode else 'not_configured'}
        if demo_mode:
            result['demo_confirmation_token'] = token
        # Вне demo почтовый адаптер должен быть подключён перед использованием регистрации.
        return result

    @app.post('/api/users/login', tags=['Пользователи'], response_model=SessionToken)
    def login(data: Login):
        with sessions() as db:
            user = db.scalar(select(User).where(User.email == str(data.email).lower()))
            if not user or not password_matches(data.password, user.password_digest) or user.blocked:
                raise HTTPException(401, 'Неверные учётные данные')
            if not user.confirmed:
                raise HTTPException(403, 'Подтвердите электронную почту')
            token = secrets.token_urlsafe(32)
            db.add(LoginSession(digest=token_hash(token), user_id=user.id, expires=time.time() + 3600))
            db.commit()
            return {'access_token': token, 'token_type': 'bearer', 'expires_in': 3600}

    @app.post('/api/users/confirm-email', tags=['Пользователи'], response_model=ConfirmationResult)
    def confirm_email(data: Confirmation):
        with sessions() as db:
            result = db.execute(update(User).where(User.confirmation_digest == token_hash(data.token),
                                                 User.confirmation_expires > time.time(),
                                                 User.confirmed.is_(False))
                                .values(confirmed=True, confirmation_digest=None, confirmation_expires=0))
            if result.rowcount != 1:
                db.rollback()
                raise HTTPException(400, 'Код недействителен или истёк')
            db.commit()
        return {'confirmed': True}

    @app.get('/api/users/me', tags=['Пользователи'], response_model=Profile)
    def me(user: User = Depends(current_user)):
        return public(user)

    @app.get('/api/users/{user_id}', tags=['Пользователи'], response_model=Profile)
    def by_id(user_id: str, user: User = Depends(current_user)):
        if user.id != user_id and user.role != 'moderator':
            raise HTTPException(403, 'Просмотр чужого профиля запрещён')
        with sessions() as db:
            target = db.get(User, user_id)
            if not target:
                raise HTTPException(404, 'Пользователь не найден')
            return public(target)

    return app


app = create_app()
