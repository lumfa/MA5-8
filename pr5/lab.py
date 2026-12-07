"""python -m pr5.lab --help. Запускать из корня course-platform."""
import argparse
import json
import os
import re
import random
import uuid
from datetime import datetime, timezone

import pika

MODES = ("exclusive", "durable", "auto-delete", "fanout", "direct", "topic")
MARKERS = {"fanout": "#", "direct": "*", "topic": "-"}
DEFAULT_PREFIX = "ikbo-66-23_zadvornaya_tsibizov"


def prefix_value(value):
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", value):
        raise ValueError("Префикс: 1–100 латинских букв, цифр, дефисов или подчёркиваний")
    return value


def queue_name(prefix, mode, subscriber="main", variant=None):
    prefix_value(prefix)
    prefix_value(subscriber)
    if variant is not None:
        if not re.fullmatch(r"[a-z]+-[0-9]+-[0-9]+_[a-z]+(?:-[a-z]+)*", prefix):
            raise ValueError("Для --variant задайте --prefix в формате группа_фамилия, например ikbo-66-23_tsibizov")
        if subscriber != "main":
            raise ValueError("Индивидуальный вариант использует одну очередь; опустите --subscriber")
        return prefix
    # В задании 1 имя строго <группа>_<фамилия>. Сценарии запускать по очереди.
    return prefix if mode in MODES[:3] else f"{prefix}_{mode}_{subscriber}"


def delay_seconds(mode, message):
    return message.count(MARKERS[mode]) if mode in MARKERS else 0


VARIANTS = {1: 'topic', 2: 'direct', 3: 'fanout', 4: 'direct'}


def variant_delay(variant, message):
    if variant == 1:
        return message.count('.')
    if variant == 2:
        return len(message)
    if variant == 3:
        return random.randint(1, 5)
    if not message.isascii() or not message.isdecimal():
        raise ValueError('Вариант 4: передайте целое число секунд в тексте')
    return int(message)


def payload(message, key):
    return {
        "event_id": str(uuid.uuid4()),
        "event_type": key,
        "occurred_at": datetime.now(timezone.utc).isoformat(),
        "course_id": "course-python-101",
        "order_id": "order-demo-001",
        "message": message,
    }


def connect():
    url = os.getenv("AMQP_URL", "amqp://courses_lab:courses_lab_local@localhost:5672/%2F")
    params = pika.URLParameters(url)
    params.heartbeat = 60
    params.blocked_connection_timeout = 30
    params.socket_timeout = 10
    return pika.BlockingConnection(params)


def declare(channel, mode, prefix, subscriber="main", bindings=None, variant=None):
    name = queue_name(prefix, mode, subscriber, variant)
    if mode in MODES[:3]:
        channel.queue_declare(queue=name, durable=mode == "durable",
                              exclusive=mode == "exclusive", auto_delete=mode == "auto-delete")
        return "", name
    exchange = f"{prefix}_{mode}_events"
    channel.exchange_declare(exchange=exchange, exchange_type=mode, durable=True)
    channel.queue_declare(queue=name, durable=variant not in (1, 3), auto_delete=variant in (1, 3))
    default_keys = {"fanout": [""], "direct": ["payment.confirmed"], "topic": ["course.*"]}
    for key in bindings or default_keys[mode]:
        channel.queue_bind(queue=name, exchange=exchange, routing_key=key)
    return exchange, name


def publish(channel, args):
    # Не объявляем очередь здесь: exclusive принадлежит соединению потребителя.
    exchange = "" if args.mode in MODES[:3] else f"{args.prefix}_{args.mode}_events"
    key = queue_name(args.prefix, args.mode) if not exchange else args.key
    variant = getattr(args, "variant", None)
    if variant:
        body = args.message.encode("utf-8")
        properties = pika.BasicProperties(content_type="text/plain", content_encoding="utf-8",
                                          message_id=str(uuid.uuid4()), delivery_mode=2 if variant in (2, 4) else 1)
    else:
        body = json.dumps(payload(args.message, args.key), ensure_ascii=False).encode("utf-8")
        persistent = args.mode in ("durable", "fanout", "topic")
        properties = pika.BasicProperties(content_type="application/json", delivery_mode=2 if persistent else 1)
    channel.confirm_delivery()
    channel.basic_publish(exchange=exchange, routing_key=key, body=body, mandatory=True,
                          properties=properties)
    print(f"CONFIRMED exchange={exchange or '(default)'} routing_key={key}", flush=True)


def consume(connection, channel, args):
    _, name = declare(channel, args.mode, args.prefix, args.subscriber, args.bind, args.variant)
    channel.basic_qos(prefetch_count=1)

    def on_message(ch, method, properties, body):
        try:
            if args.variant and properties.content_type != "application/json":
                message = body.decode("utf-8")
                event_id = properties.message_id
            else:
                event = json.loads(body)
                message = event["message"]
                event_id = event.get("event_id")
            if not isinstance(message, str):
                raise ValueError("message must be a string")
            delay = variant_delay(args.variant, message) if args.variant else delay_seconds(args.mode, message)
        except (ValueError, KeyError, TypeError, UnicodeDecodeError) as exc:
            # Учебный сценарий: некорректное сообщение отклоняется без повтора.
            print(f"REJECT invalid payload: {exc}", flush=True)
            ch.basic_nack(delivery_tag=method.delivery_tag, requeue=False)
            return
        print(f"RECEIVED queue={name} key={method.routing_key} event={event_id} "
              f"redelivered={method.redelivered} sleep={delay}s message={message}", flush=True)
        connection.sleep(delay)  # Обрабатывает heartbeat во время учебной нагрузки.
        ch.basic_ack(delivery_tag=method.delivery_tag)
        print(f"ACK queue={name}", flush=True)

    channel.basic_consume(queue=name, on_message_callback=on_message, auto_ack=False)
    print(f"READY queue={name}; Ctrl+C — остановка", flush=True)
    try:
        channel.start_consuming()
    except KeyboardInterrupt:
        channel.stop_consuming()


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("setup", "consume", "publish", "delete"))
    p.add_argument("mode", choices=MODES)
    p.add_argument("--prefix", type=prefix_value, default=DEFAULT_PREFIX)
    p.add_argument("--subscriber", type=prefix_value, default="main")
    p.add_argument("--bind", action="append", help="Повторяемый ключ привязки очереди")
    p.add_argument("--key", default="course.published")
    p.add_argument("--message", default="Курс Python опубликован")
    p.add_argument("--variant", type=int, choices=range(1, 5))
    return p


def main():
    args = parser().parse_args()
    if args.variant:
        if args.mode != VARIANTS[args.variant]:
            raise SystemExit("Тип обменника не соответствует варианту")
        try:
            queue_name(args.prefix, args.mode, args.subscriber, args.variant)
        except ValueError as exc:
            raise SystemExit(str(exc)) from exc
    if args.action == "setup" and args.mode in ("exclusive", "auto-delete"):
        raise SystemExit("Для временной очереди сначала запустите consume")
    with connect() as connection:
        channel = connection.channel()
        if args.action == "consume":
            consume(connection, channel, args)
        elif args.action == "publish":
            publish(channel, args)
        elif args.action == "setup":
            _, name = declare(channel, args.mode, args.prefix, args.subscriber, args.bind, args.variant)
            print(f"DECLARED {name}")
        else:
            # Защита от случайного удаления сообщений или активной очереди.
            name = queue_name(args.prefix, args.mode, args.subscriber, args.variant)
            channel.queue_delete(queue=name, if_unused=True, if_empty=True)
            print(f"DELETED {name}")


if __name__ == "__main__":
    main()
