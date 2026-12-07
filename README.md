# Онлайн-платформа продажи курсов

Практики 5–8, Валерия Задворная и Максим Цибизов, ИКБО-66-23. Совместный проект. Четыре HTTP-приложения обслуживают один путь: регистрация → публикация курса → корзина → заказ → доступ к материалам. Два курса можно купить одним заказом. Модератор имитирует подтверждение платежа в учебном режиме. Для корзины с нулевой суммой доступ открывается без платёжной операции.

## Стек и точки входа

Python, FastAPI, Uvicorn, SQLAlchemy, PostgreSQL (Compose) или отдельные базы SQLite (локально), RabbitMQ и Pika для ПР5, pytest и HTTPX для проверок. В деморежиме одноразовый код подтверждения почты возвращает API. Для каждого приложения интерактивная документация находится по адресу /docs.

| Сервис | Порт | База | Основные операции |
|---|---:|---|---|
| users | 8001 | users_db | регистрация, подтверждение email, вход, текущий профиль, профиль по ID |
| courses | 8002 | courses_db | создание, каталог, карточка, отправка на модерацию, публикация |
| orders | 8003 | orders_db | оформление корзины, просмотр своего заказа, учебное подтверждение |
| access | 8004 | access_db | выдача прав по заказу, список моих курсов |

Пример адреса Swagger: http://127.0.0.1:8003/docs. Панель RabbitMQ при запуске через Compose: http://127.0.0.1:15672, AMQP-порт 5672. Реквизиты локального брокера указаны в compose.pr5.yaml.

## Быстрый запуск

Скачайте именно версию с каталогами services, pr5 и tests. Выполняйте команды из корня проекта. Подходит Python 3.12 или 3.13.

~~~sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-verified.txt
python run_local.py
~~~

В Windows используйте py -m venv .venv и .venv\Scripts\Activate.ps1. Программа создаст учебных авторов и модератора, четыре процесса и четыре локальные базы в data/. Пароль стенда по умолчанию DemoPassword123!, автор valeria@example.org, модератор moderator@example.org. Для отдельного студента зарегистрируйтесь через users или запустите готовый сценарий во втором терминале:

~~~sh
python tests/check_compose.py
~~~

Остановка локального запуска — Ctrl+C. Для Docker:

~~~sh
docker compose up -d --build --wait
docker compose exec -T -e DEMO_PASSWORD=DemoPassword123! users-service python -m services.seed
docker compose ps
python tests/check_compose.py
docker compose -f compose.pr5.yaml up -d --wait
~~~

При первом старте PostgreSQL выполняет db/init.sql. Для перехода со старого стенда с двумя базами примените создание новых ролей и баз к существующему экземпляру либо используйте отдельный новый том. Обычная остановка с сохранением данных: docker compose stop. Используйте демонстрационные реквизиты только в локальном окружении.

## ПР5. Обмен сообщениями

В примерах A и B — отдельные терминалы с активированным окружением. По умолчанию команды работают со стендом из compose.pr5.yaml; другой брокер указывается через AMQP_URL. Используйте уникальный префикс для каждого опыта.

**Постоянная очередь.** В терминале A:
~~~sh
python -m pr5.lab setup durable --prefix lab_d
python -m pr5.lab publish durable --prefix lab_d --key payment.confirmed --message order-run-01
docker compose -f compose.pr5.yaml exec -T rabbitmq rabbitmqctl list_queues name messages_ready
docker compose -f compose.pr5.yaml restart rabbitmq
docker compose -f compose.pr5.yaml up -d --wait
~~~
В B: `python -m pr5.lab consume durable --prefix lab_d`. Найдите order-run-01 и ACK. Персистентность здесь включена и для очереди, и для сообщения.

**Автоудаляемая очередь.** В B запустите `python -m pr5.lab consume auto-delete --prefix lab_a`. Дождитесь READY, затем в A выполните `python -m pr5.lab publish auto-delete --prefix lab_a --message lesson-01`. Посмотрите список очередей до и после Ctrl+C в B.

**Рассылка.** Запустите по одному подписчику в B и C, дождитесь READY, затем опубликуйте в A:
~~~sh
# B
python -m pr5.lab consume fanout --subscriber orders --prefix lab_f
# C
python -m pr5.lab consume fanout --subscriber access --prefix lab_f
# A
python -m pr5.lab publish fanout --key payment.confirmed --message order-run-02 --prefix lab_f
~~~
Сравните event_id. Для direct подпишите access на payment.confirmed и payments на refund.approved через --bind. Для topic подпишите catalog на 'course.*' и orders на 'payment.#'. Опубликуйте события с --key course.published и payment.confirmed. Для exclusive подписчик первым создаёт очередь, а закрытие его соединения удаляет её.

| Вариант методички | Параметры подписчика и издателя | Очередь | Задержка |
|---|---|---|---|
| 1 | topic --variant 1 | автоудаляемая | количество точек в тексте |
| 2 | direct --variant 2 | постоянная | длина текста |
| 3 | fanout --variant 3 | автоудаляемая | случайно 1–5 с |
| 4 | direct --variant 4 | постоянная | целое число секунд в тексте |

**Индивидуальные демонстрации.** Вариант 2 — Валерия Задворная; вариант 4 — Максим Цибизов. В обоих случаях exchange типа direct, очередь постоянная, сообщение сохраняемое. Терминал B запускают первым. После READY в терминале A выполняют публикацию.

~~~sh
# Валерия, B
python -m pr5.lab consume direct --variant 2 --prefix ikbo-66-23_zadvornaya --bind payment.confirmed
# Валерия, A
python -m pr5.lab publish direct --variant 2 --prefix ikbo-66-23_zadvornaya --key payment.confirmed --message order
# Максим, B
python -m pr5.lab consume direct --variant 4 --prefix ikbo-66-23_tsibizov --bind payment.confirmed
# Максим, A
python -m pr5.lab publish direct --variant 4 --prefix ikbo-66-23_tsibizov --key payment.confirmed --message 3
~~~

В индивидуальном режиме тело AMQP передаётся как текст UTF-8. Идентификатор сообщения находится в свойстве message_id. В варианте 2 слово order даёт sleep=5s по числу символов. В варианте 4 значение 3 даёт sleep=3s. Оба получателя вернули ACK. [Снимок Валерии](evidence/individual-zadvornaya-v2.png) · [Снимок Максима](evidence/individual-tsibizov-v4.png). В индивидуальном режиме имя очереди совпадает с --prefix. Без --variant доступны групповые демонстрации исходного проекта с маркерами #, * и -. Потребитель ПР5 имитирует обработку события, а рабочие четыре сервиса взаимодействуют по HTTP.

**Таблица маршрутизации событий.**

| Событие (ключ публикации) | Тип обменника | Ключ привязки | Подписчик | Хранение | Назначение |
|---|---|---|---|---|---|
| course.published | topic | course.* | catalog | Постоянные | Уведомить каталог о публикации. |
| payment.confirmed | fanout | все привязки | orders, access¹ | Постоянные | Доставить копию заказам и доступу. |
| payment.confirmed | direct | payment.confirmed | access | Очередь постоянная, сообщение временное | Проверить основание выдачи доступа. |
| refund.approved | direct | refund.approved | payments | Очередь постоянная, сообщение временное | Передать решение на исполнение возврата. |
| payment.confirmed | topic | payment.# | orders | Постоянные | Принять сведения об оплате заказа. |
| payment.refunded² | topic | payment.refunded | access | Постоянные | Отозвать права по полностью возвращённой покупке. |

Имена для многоподписного стенда: обменник `<prefix>_<тип>_events`, очередь `<prefix>_<тип>_<подписчик>`. ¹ Две независимые очереди. ² Проектный маршрут полного возврата; чтобы воспроизвести его отдельно, используйте новый префикс, подпишите access на точный ключ payment.refunded и публикуйте с тем же ключом. «Постоянные» относится к очереди и сообщению. Обменники сохраняются после перезапуска. В полной системе получатель выполняет указанное действие; в ПР5 задержка имитирует обработку и затем отправляется ACK.

## ПР6–7. Контракты и публикация курса

Схемы запросов и успешных ответов: [users](openapi/users.json), [courses](openapi/courses.json), [orders](openapi/orders.json), [access](openapi/access.json). Покупатель регистрируется, подтверждает код и получает Bearer token. Автор создаёт курс, отправляет его на модерацию, модератор публикует. Сервис курсов проверяет пользователя через GET /api/users/me. Черновики скрыты от посторонних.

POST /api/orders принимает JSON с массивом course_ids, заголовок Authorization и Idempotency-Key. Сервис запрашивает публичные карточки у courses, сохраняет цену каждой позиции в RUB. Уникальность пары «покупатель + ключ» защищает от дублирования. Повтор с другим составом вернёт 409. GET /api/orders/{order_id} доступен покупателю. POST /api/orders/{order_id}/demo-confirm доступен модератору при DEMO_MODE=1; смена статуса имитирует оплату. Для реального эквайринга требуется отдельная интеграция.

POST /api/access/orders/{order_id} проверяет пользователя, читает заказ с его токеном и выдаёт права только при paid либо free. Ожидающий оплаты заказ даёт 409. Повторная выдача не дублирует строки. GET /api/access возвращает уникальные курсы текущего пользователя.

### Индивидуальная защита на общем стенде

Проект выполнен совместно. Для защиты у каждого участника своя пара сервисов. Перед началом запустите стенд и создайте учебные аккаунты по инструкции выше. Выполните команды последовательно из одного каталога. Файл содержит только ID опубликованных курсов.

| Участник | Команда | Что проверить |
|---|---|---|
| Валерия Задворная · users и courses | `python tests/check_compose.py --publish course-ids.json` | courses запрашивает профиль у users. Прямая публикация автором даёт 403. После модерации два курса появляются в каталоге. |
| Максим Цибизов · orders и access | `python tests/check_compose.py --purchase course-ids.json` | orders читает цены у courses. access проверяет статус у orders. Заказ на 1 990 руб. даёт 409 до подтверждения оплаты и 200 после. Бесплатный заказ даёт 200 сразу. |

Обе строки PASS в [журнале развёртывания по SSH](evidence/ssh-deployment.txt) содержат одинаковые ID курсов. Перезапуск первого этапа создаёт новую пару курсов и обновляет файл.

## ПР8. Проверки

~~~sh
python verify.py
# На машине с Docker Engine
python verify.py --full
~~~

verify.py запускает pytest и HTTP-сценарии с временными БД. Освободите порты 8001–8004 перед запуском. Полный режим дополнительно собирает контейнеры, проверяет публикацию и покупку на PostgreSQL и запускает десять тестов живого брокера. Пример отдельного полного запуска pytest при готовом брокере:

~~~sh
RUN_RABBITMQ_TESTS=1 python -m pytest tests pr5 -q
~~~

Свежие журналы и иллюстрации опытов находятся в [evidence](evidence/). Файл http-four.txt содержит один сквозной сценарий с созданием двух курсов и двух заказов. Файл http-failure.txt фиксирует отказ users-service. Тесты с SQLite проверяют уникальность, хранение суммы, видимость курсов и покупки, повтор операций и права доступа.

## Развёртывание и структура

Workflow .github/workflows/ci-cd.yml проверяет приложения и контейнерный стенд на GitHub Actions при push в main, при pull request и по ручному запросу. Для учебной демонстрации использована локальная Linux-ВМ Colima с доступом по SSH. Внешний сервер команде не выделялся.

Из корня проекта запустите `sh deploy/verify-ssh.sh colima-ma58`. Для другой учебной Linux-машины подставьте её SSH-алиас. Нужны авторизация по ключу, Docker Engine с Compose и права пользователя на Docker. Порты 8001–8004 должны быть доступны проекту. Скрипт передаёт исходники в отдельный каталог домашнего каталога пользователя на ВМ, собирает и запускает проект Compose `courses-platform`, подготавливает аккаунты и выполняет обе части защиты. При повторном запуске используются тот же проект и том данных. Порты доступны внутри ВМ через loopback. Для просмотра Swagger с рабочего компьютера можно открыть туннель `ssh -L 18002:127.0.0.1:8002 colima-ma58` и перейти на http://127.0.0.1:18002/docs.

~~~text
services/        users.py, courses.py, orders.py, access.py; общие модули и запуск
deploy/          запуск и демонстрация четырёх сервисов на Linux по SSH
db/              SQL для четырёх изолированных баз и ролей
pr5/             CLI RabbitMQ, локальные и live-тесты
tests/           компонентные, интеграционные и сквозные HTTP-проверки
openapi/         четыре схемы HTTP API
evidence/        журналы и снимки реальных прогонов
.github/         конфигурация CI
compose.yaml     четыре приложения и PostgreSQL
compose.pr5.yaml RabbitMQ с Management UI
~~~

При ENABLE_DELIVERY=true и настроенных секретах DOCKERHUB_USERNAME и DOCKERHUB_TOKEN успешный прогон основной ветки разрешает публикацию образов четырёх сервисов в Docker Hub с тегом SHA. Публикация и внешний сервер в этой проверке не использовались.

Подтверждения текущей версии: [48 тестов](evidence/pytest-live.txt), [полный Docker-прогон](evidence/compose-full.txt), [контейнеры](evidence/containers.txt), [запросы и ответы](evidence/api-examples.json), [путь покупки](evidence/http-four.txt), [отказ сервиса пользователей](evidence/http-failure.txt), [перезапуск брокера](evidence/02-restart.png), [рассылка](evidence/05-fanout.png).
