"""courses-service: пять бизнес-маршрутов; проверка пользователя через HTTP."""
import os
import uuid
from contextlib import asynccontextmanager
from decimal import Decimal

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Numeric, String, Text, select, text, update
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from services.common import database


class Base(DeclarativeBase):
    pass


class Course(Base):
    __tablename__ = 'courses'
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    author_id: Mapped[str] = mapped_column(String(36), index=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)
    syllabus: Mapped[str] = mapped_column(Text)
    price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(String(3), default='RUB')
    status: Mapped[str] = mapped_column(String(30), default='draft', index=True)
    approved_by: Mapped[str | None] = mapped_column(String(36), nullable=True)


class NewCourse(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=10, max_length=10000)
    syllabus: str = Field(min_length=10, max_length=10000)
    price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)


class CourseCard(BaseModel):
    id: str
    author_id: str
    title: str
    description: str
    syllabus: str
    price: float
    currency: str
    status: str
    approved_by: str | None


class CatalogPage(BaseModel):
    items: list[CourseCard]
    limit: int
    offset: int


def public(course):
    return {key: getattr(course, key) for key in ('id', 'author_id', 'title', 'description', 'syllabus',
                                                'price', 'currency', 'status', 'approved_by')}


from services.auth import identity

def create_app(db_url=None):
    engine, sessions = database(db_url or os.getenv('COURSES_DATABASE_URL', 'sqlite:///./courses.db'))

    @asynccontextmanager
    async def lifespan(app):
        Base.metadata.create_all(engine)
        yield
        engine.dispose()

    app = FastAPI(title='Платформа курсов — каталог', version='1.0.0', lifespan=lifespan)
    app.state.sessions = sessions
    app.state.engine = engine

    @app.get('/health', tags=['Технические'])
    def health():
        with sessions() as db:
            db.execute(text('SELECT 1'))
        return {'status': 'ok', 'service': 'courses-service'}

    @app.post('/api/courses', status_code=201, tags=['Курсы'], response_model=CourseCard)
    def create(data: NewCourse, user: dict = Depends(identity)):
        if user['role'] != 'author' or not user['confirmed']:
            raise HTTPException(403, 'Нужен подтверждённый аккаунт автора')
        course = Course(id=str(uuid.uuid4()), author_id=user['id'], status='draft', currency='RUB',
                        **data.model_dump())
        with sessions() as db:
            db.add(course)
            db.commit()
        return public(course)

    @app.get('/api/courses', tags=['Курсы'], response_model=CatalogPage)
    def catalog(limit: int = Query(default=20, ge=1, le=100), offset: int = Query(default=0, ge=0)):
        with sessions() as db:
            rows = db.scalars(select(Course).where(Course.status == 'published')
                              .order_by(Course.id).offset(offset).limit(limit)).all()
            return {'items': [public(c) for c in rows], 'limit': limit, 'offset': offset}

    @app.get('/api/courses/{course_id}', tags=['Курсы'], response_model=CourseCard)
    async def by_id(course_id: str, authorization: str | None = Header(default=None)):
        with sessions() as db:
            course = db.get(Course, course_id)
            if not course:
                raise HTTPException(404, 'Курс не найден')
            if course.status != 'published':
                if not authorization:
                    raise HTTPException(404, 'Курс не найден')
                user = await identity(authorization)
                if user['id'] != course.author_id and user['role'] != 'moderator':
                    raise HTTPException(404, 'Курс не найден')
            return public(course)

    @app.post('/api/courses/{course_id}/submit', tags=['Курсы'], response_model=CourseCard)
    def submit(course_id: str, user: dict = Depends(identity)):
        with sessions() as db:
            course = db.get(Course, course_id)
            if not course:
                raise HTTPException(404, 'Курс не найден')
            if user['role'] != 'author' or user['id'] != course.author_id or not user['confirmed']:
                raise HTTPException(403, 'Отправлять курс может его автор')
            result = db.execute(update(Course).where(Course.id == course_id, Course.status == 'draft')
                                .values(status='pending_moderation'))
            if result.rowcount != 1:
                raise HTTPException(409, 'Курс уже отправлен или опубликован')
            db.commit()
            db.refresh(course)
            return public(course)

    @app.post('/api/courses/{course_id}/publish', tags=['Курсы'], response_model=CourseCard)
    def publish(course_id: str, user: dict = Depends(identity)):
        if user['role'] != 'moderator' or not user['confirmed']:
            raise HTTPException(403, 'Публикация доступна только модератору')
        with sessions() as db:
            course = db.get(Course, course_id)
            if not course:
                raise HTTPException(404, 'Курс не найден')
            # Одобрение и публикация — одна транзакция учебного фрагмента.
            result = db.execute(update(Course).where(Course.id == course_id,
                                                      Course.status == 'pending_moderation')
                                .values(status='published', approved_by=user['id']))
            if result.rowcount != 1:
                raise HTTPException(409, 'Курс должен пройти отправку на модерацию')
            db.commit()
            db.refresh(course)
            return public(course)

    return app


app = create_app()
