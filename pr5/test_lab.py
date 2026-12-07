"""Локальные проверки логики. Не заменяют проверку RabbitMQ."""
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from pr5.lab import declare, delay_seconds, payload, prefix_value, publish, queue_name


@pytest.mark.parametrize("mode,text,seconds", [
    ("fanout", "Курс опубликован ###", 3),
    ("direct", "Оплата подтверждена **", 2),
    ("topic", "Курс опубликован ----", 4),
    ("durable", "Оплата ###", 0),
])
def test_load_marker(mode, text, seconds):
    assert delay_seconds(mode, text) == seconds


@pytest.mark.parametrize("value", ["", "../../queue", "очередь", "a" * 101])
def test_invalid_prefix(value):
    with pytest.raises(ValueError):
        prefix_value(value)


def test_exact_queue_name_and_subscribers():
    assert queue_name("ikbo-66-23_zadvornaya", "exclusive") == "ikbo-66-23_zadvornaya"
    assert queue_name("group_name", "fanout", "access") != queue_name("group_name", "fanout", "orders")


@pytest.mark.parametrize("mode,durable,exclusive,auto_delete", [
    ("exclusive", False, True, False), ("durable", True, False, False),
    ("auto-delete", False, False, True),
])
def test_lifecycle_declaration(mode, durable, exclusive, auto_delete):
    channel = Mock()
    declare(channel, mode, "group_name")
    channel.queue_declare.assert_called_once_with(queue="group_name", durable=durable,
                                                  exclusive=exclusive, auto_delete=auto_delete)


def test_publisher_does_not_redeclare_exclusive_queue():
    channel = Mock()
    args = SimpleNamespace(mode="exclusive", prefix="group_name", key="course.published", message="Курс")
    publish(channel, args)
    channel.queue_declare.assert_not_called()
    kwargs = channel.basic_publish.call_args.kwargs
    assert kwargs["mandatory"] is True
    assert json.loads(kwargs["body"])["message"] == "Курс"


@pytest.mark.parametrize("mode,persistence", [("durable", 2), ("fanout", 2), ("topic", 2), ("direct", 1)])
def test_message_persistence(mode, persistence):
    channel = Mock()
    publish(channel, SimpleNamespace(mode=mode, prefix="group_name", key="payment.confirmed", message="Оплата"))
    assert channel.basic_publish.call_args.kwargs["properties"].delivery_mode == persistence
    channel.confirm_delivery.assert_called_once()


def test_topic_bindings():
    channel = Mock()
    declare(channel, "topic", "group_name", "catalog", ["course.*", "payment.#"])
    assert [c.kwargs["routing_key"] for c in channel.queue_bind.call_args_list] == ["course.*", "payment.#"]


def test_event_ids_are_unique():
    assert payload("test", "course.published")["event_id"] != payload("test", "course.published")["event_id"]


def test_individual_queue_name_contract():
    for personal in ('ikbo-66-23_zadvornaya', 'ikbo-66-23_tsibizov'):
        assert queue_name(personal, 'topic', variant=1) == personal
    for invalid in ('ikbo-66-23_zadvornaya_tsibizov', 'demo', 'ikbo-66-23_tsibizov_v4'):
        with pytest.raises(ValueError):
            queue_name(invalid, 'direct', variant=4)
