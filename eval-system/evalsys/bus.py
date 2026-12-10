"""Step 7. The message bus: Kafka in Docker, or an in-memory stand-in for tests.

Both have the same three methods, so the stream code never knows which one it is talking to:
    publish(topic, key, value)   value is a dict, sent as JSON
    consume(topic, group, ...)   yields dicts; stops after idle_timeout seconds with no message
    flush()
"""
from __future__ import annotations

import json
import os
import time
from collections import defaultdict
from collections.abc import Iterator

SUBMITTED = "claims.submitted"
DECIDED = "claims.decided"


class InMemoryBus:
    def __init__(self) -> None:
        self.topics: dict[str, list[tuple[str, dict]]] = defaultdict(list)
        self.offsets: dict[tuple[str, str], int] = defaultdict(int)

    def ensure_topics(self, topics: list[str]) -> None:
        for t in topics:
            self.topics.setdefault(t, [])

    def publish(self, topic: str, key: str, value: dict) -> None:
        self.topics[topic].append((key, json.loads(json.dumps(value))))   # copy, like a real broker

    def flush(self) -> None:
        pass

    def consume(self, topic: str, group: str, idle_timeout: float = 0.0,
                max_messages: int | None = None, commit: bool = True) -> Iterator[dict]:
        start = self.offsets[(topic, group)]
        for i, (_, value) in enumerate(self.topics[topic][start:], start=start):
            if max_messages is not None and i - start >= max_messages:
                return
            yield value
            if commit:
                self.offsets[(topic, group)] = i + 1


class KafkaBus:
    STARTUP_TIMEOUT = 30.0

    def __init__(self, bootstrap: str | None = None) -> None:
        from confluent_kafka import Producer

        self.bootstrap = bootstrap or os.getenv("KAFKA_BOOTSTRAP", "localhost:9094")
        # acks=all + idempotence: a decided claim is never lost or written twice by a retry.
        self.producer = Producer({"bootstrap.servers": self.bootstrap, "acks": "all",
                                  "enable.idempotence": True})

    def ensure_topics(self, topics: list[str], partitions: int = 3) -> None:
        from confluent_kafka.admin import AdminClient, NewTopic

        admin = AdminClient({"bootstrap.servers": self.bootstrap})
        existing = admin.list_topics(timeout=10).topics
        new = [NewTopic(t, num_partitions=partitions, replication_factor=1) for t in topics if t not in existing]
        for future in (admin.create_topics(new).values() if new else []):
            try:
                future.result()
            except Exception as exc:          # created by someone else in the meantime: fine
                if "TOPIC_ALREADY_EXISTS" not in str(exc):
                    raise

    def publish(self, topic: str, key: str, value: dict) -> None:
        # key = claim id: every event for one claim lands on the same partition, in order.
        self.producer.produce(topic, key=key.encode(), value=json.dumps(value).encode())
        self.producer.poll(0)

    def flush(self) -> None:
        self.producer.flush(10)

    def consume(self, topic: str, group: str, idle_timeout: float = 5.0,
                max_messages: int | None = None, commit: bool = True) -> Iterator[dict]:
        from confluent_kafka import Consumer

        consumer = Consumer({"bootstrap.servers": self.bootstrap, "group.id": group,
                             "auto.offset.reset": "earliest", "enable.auto.commit": False})
        # The idle clock starts when partitions are assigned: joining a group on a fresh broker
        # can take several seconds, and that wait must not count as "no more messages".
        assigned: list[bool] = []
        consumer.subscribe([topic], on_assign=lambda c, parts: assigned.append(True))
        seen, last, started = 0, time.monotonic(), time.monotonic()
        try:
            while max_messages is None or seen < max_messages:
                msg = consumer.poll(0.5)
                if msg is None:
                    if not assigned:
                        last = time.monotonic()
                        if idle_timeout and last - started > self.STARTUP_TIMEOUT:
                            raise TimeoutError(f"no partitions assigned for {topic} after "
                                               f"{self.STARTUP_TIMEOUT:.0f}s: is Kafka up at {self.bootstrap}?")
                    elif idle_timeout and time.monotonic() - last > idle_timeout:
                        return
                    continue
                if msg.error():
                    continue          # e.g. partition EOF or topic not created yet: keep polling
                last = time.monotonic()
                seen += 1
                yield json.loads(msg.value())
                if commit:            # commit after the work is done: at-least-once processing
                    consumer.commit(msg, asynchronous=False)
        finally:
            consumer.close()


def get_bus():
    return KafkaBus() if os.getenv("EVAL_BUS", "memory") == "kafka" else InMemoryBus()
