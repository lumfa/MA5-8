"""Заказ фиксирует состав и стоимость корзины на момент оформления."""
import os
from decimal import Decimal
from uuid import UUID, uuid4

from fastapi import Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import JSON, Numeric, String, UniqueConstraint, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from services.auth import identity
from services.commerce import application, read_resource


class Base(DeclarativeBase):
    pass


class Order(Base):
    __tablename__ = 'orders'
    __table_args__ = (UniqueConstraint('buyer_id', 'request_key'),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    buyer_id: Mapped[str] = mapped_column(String(36))
    request_key: Mapped[str] = mapped_column(String(100))
    items: Mapped[list] = mapped_column(JSON)
    total: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    status: Mapped[str] = mapped_column(String(20))


class Basket(BaseModel):
    course_ids: list[UUID] = Field(min_length=1, max_length=30)


class OrderItem(BaseModel):
    course_id: str
    price: str


class OrderDetails(BaseModel):
    id: str
    buyer_id: str
    items: list[OrderItem]
    total: str
    currency: str
    status: str


def public(row):
    return dict(id=row.id, buyer_id=row.buyer_id, items=row.items, total=str(row.total),
                currency='RUB', status=row.status)


def create_app(db_url=None):
    app, sessions = application('orders', 'Заказы', Base.metadata, db_url)

    @app.post('/api/orders', status_code=201, response_model=OrderDetails)
    async def create(basket: Basket, user: dict = Depends(identity),
                     idempotency_key: str = Header(min_length=1, max_length=100)):
        ids = sorted(map(str, basket.course_ids))
        if len(set(ids)) != len(ids):
            raise HTTPException(422, 'Повтор курса в корзине')
        def existing(db):
            row = db.scalar(select(Order).where(Order.buyer_id == user['id'], Order.request_key == idempotency_key))
            if row and [item['course_id'] for item in row.items] != ids:
                raise HTTPException(409, 'Ключ уже использован для другой корзины')
            return public(row) if row else None
        with sessions() as db:
            prior = existing(db)
        if prior:
            return prior
        items = []
        for course_id in ids:
            course = await read_resource('courses', 8002, '/api/courses/' + course_id)
            items.append(dict(course_id=course_id, price=format(Decimal(str(course['price'])), '.2f')))
        total = sum(Decimal(item['price']) for item in items)
        row = Order(id=str(uuid4()), buyer_id=user['id'], items=items, total=total,
                    request_key=idempotency_key, status='free' if total == 0 else 'awaiting_payment')
        with sessions() as db:
            db.add(row)
            try:
                db.commit()
            except IntegrityError:
                db.rollback()
                prior = existing(db)
                if prior:
                    return prior
                raise
            return public(row)

    @app.get('/api/orders/{order_id}', response_model=OrderDetails)
    def detail(order_id: UUID, user: dict = Depends(identity)):
        with sessions() as db:
            row = db.get(Order, str(order_id))
            if not row or row.buyer_id != user['id']:
                raise HTTPException(404, 'Заказ не найден')
            return public(row)

    @app.post('/api/orders/{order_id}/demo-confirm', response_model=OrderDetails)
    def confirm(order_id: UUID, user: dict = Depends(identity)):
        if os.getenv('DEMO_MODE') != '1' or user['role'] != 'moderator':
            raise HTTPException(403, 'Требуется модератор учебного стенда')
        with sessions() as db:
            db.execute(update(Order).where(Order.id == str(order_id), Order.status == 'awaiting_payment')
                       .values(status='paid'))
            db.commit()
            row = db.get(Order, str(order_id))
            if not row:
                raise HTTPException(404, 'Заказ не найден')
            if row.status != 'paid':
                raise HTTPException(409, 'Оплата для этого заказа не требуется')
            return public(row)

    return app


app = create_app()
