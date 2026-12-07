"""RUN_RABBITMQ_TESTS=1 python -m pytest pr5/test_broker_live.py -v.
Реальный брокер обязателен. Уникальные имена и очистка собственных очередей.
"""
import os
import uuid
from types import SimpleNamespace

import pika
import pytest
from pr5.lab import connect, declare, publish

pytestmark = pytest.mark.skipif(os.getenv("RUN_RABBITMQ_TESTS") != "1",
                                reason="Нужен реальный RabbitMQ и RUN_RABBITMQ_TESTS=1")


@pytest.fixture
def broker():
    connection = connect()
    channel = connection.channel()
    prefix = "ikbo-66-23_test_" + uuid.uuid4().hex[:12]
    yield connection, channel, prefix
    if connection.is_open:
        connection.close()


@pytest.mark.parametrize("mode,key,expected", [
    ("fanout", "course.published", (True, True)),
    ("direct", "payment.confirmed", (True, False)),
    ("topic", "course.published", (True, False)),
])
def test_routing(broker, mode, key, expected):
    _, channel, prefix = broker
    binding_a = "payment.confirmed" if mode == "direct" else "course.*"
    binding_b = "refund.approved" if mode == "direct" else "payment.#"
    exchange, queue_a = declare(channel, mode, prefix, "a", [binding_a])
    _, queue_b = declare(channel, mode, prefix, "b", [binding_b])
    try:
        channel.confirm_delivery()
        channel.basic_publish(exchange, key, b'{"message":"test"}', mandatory=True,
                              properties=pika.BasicProperties(delivery_mode=2))
        delivered = []
        for queue in (queue_a, queue_b):
            method, _, body = channel.basic_get(queue, auto_ack=False)
            delivered.append(method is not None)
            if method:
                assert body == b'{"message":"test"}'
                channel.basic_ack(method.delivery_tag)
        assert tuple(delivered) == expected
    finally:
        channel.queue_delete(queue_a)
        channel.queue_delete(queue_b)
        channel.exchange_delete(exchange)


def test_exclusive_cannot_be_consumed_by_other_connection(broker):
    _, channel, prefix = broker
    declare(channel, "exclusive", prefix)
    with connect() as other:
        with pytest.raises(pika.exceptions.ChannelClosedByBroker) as caught:
            other.channel().basic_get(prefix)
        assert caught.value.reply_code == 405


def test_auto_delete_after_last_consumer(broker):
    _, channel, prefix = broker
    declare(channel, "auto-delete", prefix)
    tag = channel.basic_consume(prefix, lambda *args: None)
    channel.basic_cancel(tag)
    with pytest.raises(pika.exceptions.ChannelClosedByBroker) as caught:
        channel.queue_declare(queue=prefix, passive=True)
    assert caught.value.reply_code == 404


def test_unacknowledged_delivery_is_requeued(broker):
    connection, channel, prefix = broker
    declare(channel, "durable", prefix)
    channel.confirm_delivery()
    channel.basic_publish("", prefix, b"payment.confirmed", mandatory=True,
                          properties=pika.BasicProperties(delivery_mode=2))
    method, _, _ = channel.basic_get(prefix, auto_ack=False)
    assert method is not None
    channel.close()  # Канал закрыт до ACK; сообщение возвращается в очередь.
    channel = connection.channel()
    try:
        method, _, body = channel.basic_get(prefix, auto_ack=False)
        assert method is not None and method.redelivered
        assert body == b"payment.confirmed"
        channel.basic_ack(method.delivery_tag)
    finally:
        channel.queue_delete(prefix)


@pytest.mark.parametrize('variant,mode', [(1,'topic'), (2,'direct'), (3,'fanout'), (4,'direct')])
def test_individual_queue_binding(broker, variant, mode):
    _, channel, _ = broker
    # Изолированные тестовые фамилии, чтобы не затронуть очереди студентов.
    letters = uuid.uuid4().hex.translate(str.maketrans('0123456789', 'ghijklmnop'))
    personal = 'ikbo-66-23_test' + letters
    key = 'course.published'
    exchange, name = declare(channel, mode, personal, bindings=[key], variant=variant)
    try:
        assert name == personal
        channel.queue_declare(queue=personal, durable=variant in (2, 4), auto_delete=variant in (1, 3))
        message = 'order' if variant == 2 else '2'
        publish(channel, SimpleNamespace(mode=mode, prefix=personal, key=key, message=message, variant=variant))
        method, props, body = channel.basic_get(personal, auto_ack=False)
        assert method and body == message.encode('utf-8')
        assert props.content_type == 'text/plain' and props.message_id
        assert props.delivery_mode == (2 if variant in (2, 4) else 1)
        channel.basic_ack(method.delivery_tag)
    finally:
        channel.queue_delete(queue=name)
        channel.exchange_delete(exchange)
