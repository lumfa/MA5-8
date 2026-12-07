"""Права на курсы по оплаченному или бесплатному заказу."""
from uuid import UUID

from fastapi import Depends, Header, HTTPException
from pydantic import BaseModel
from sqlalchemy import String, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from services.auth import identity
from services.commerce import application, read_resource


class Base(DeclarativeBase):
    pass


class Grant(Base):
    __tablename__ = 'grants'
    order_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    course_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)


class CourseRights(BaseModel):
    course_ids: list[str]


class OrderGrant(CourseRights):
    order_id: str


def create_app(db_url=None):
    app, sessions = application('access', 'Доступ к курсам', Base.metadata, db_url)

    @app.post('/api/access/orders/{order_id}', response_model=OrderGrant)
    async def grant(order_id: UUID, authorization: str = Header(), user: dict = Depends(identity)):
        order = await read_resource('orders', 8003, '/api/orders/' + str(order_id),
                                    {'Authorization': authorization})
        if order['buyer_id'] != user['id']:
            raise HTTPException(404, 'Заказ не найден')
        if order['status'] not in ('paid', 'free'):
            raise HTTPException(409, 'Заказ ожидает оплаты')
        ids = sorted(item['course_id'] for item in order['items'])
        with sessions() as db:
            existing = select(Grant.course_id).where(Grant.order_id == str(order_id), Grant.user_id == user['id'])
            if sorted(db.scalars(existing)) != ids:
                db.add_all(Grant(user_id=user['id'], course_id=i, order_id=str(order_id)) for i in ids)
                try:
                    db.commit()
                except IntegrityError:
                    db.rollback()
                    if sorted(db.scalars(existing)) != ids:
                        raise
        return {'order_id': str(order_id), 'course_ids': ids}

    @app.get('/api/access', response_model=CourseRights)
    def my_courses(user: dict = Depends(identity)):
        with sessions() as db:
            ids = db.scalars(select(Grant.course_id).where(Grant.user_id == user['id'])
                             .distinct().order_by(Grant.course_id)).all()
        return {'course_ids': ids}

    return app


app = create_app()
