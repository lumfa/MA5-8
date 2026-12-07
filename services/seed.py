"""Создаёт авторов и модератора только по явной команде администратора стенда."""
import os
import uuid
from sqlalchemy import select
from services.common import database, password_hash
from services.users import Base, User


def main():
    password = os.environ['DEMO_PASSWORD']
    if len(password) < 10:
        raise SystemExit('DEMO_PASSWORD должен содержать минимум 10 символов')
    engine, sessions = database(os.getenv('USERS_DATABASE_URL', 'sqlite:///./users.db'))
    Base.metadata.create_all(engine)
    with sessions() as db:
        for email, name, role in [
            ('valeria@example.org', 'Валерия Задворная', 'author'),
            ('maxim@example.org', 'Максим Цибизов', 'author'),
            ('moderator@example.org', 'Модератор платформы', 'moderator'),
        ]:
            if not db.scalar(select(User).where(User.email == email)):
                db.add(User(id=str(uuid.uuid4()), email=email, name=name, role=role,
                            password_digest=password_hash(password), confirmed=True))
        db.commit()
    engine.dispose()
    print('Демонстрационные аккаунты подготовлены; существующие аккаунты не изменены')


if __name__ == '__main__':
    main()
