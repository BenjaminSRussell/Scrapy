"""ensure_topics against the TopicAdmin trait, using an in-memory fake (no broker, no confluent_kafka needed).

The trait is ``src.utils.kafka_topics.TopicAdmin``. The fake records what was created and can fail chosen topics.
"""

from __future__ import annotations

from types import SimpleNamespace

from src.utils.kafka_topics import TopicAdmin, TopicSpec, ensure_topics


class FakeNewTopic:
    def __init__(self, topic, num_partitions=-1, replication_factor=-1, config=None):
        self.topic = topic
        self.num_partitions = num_partitions
        self.replication_factor = replication_factor
        self.config = config or {}


class FakeFuture:
    def __init__(self, exc=None):
        self.exc = exc

    def result(self):
        if self.exc:
            raise self.exc


class FakeTopicAdmin:
    """In-memory TopicAdmin: a set of existing topic names and per-topic create errors."""

    def __init__(self, existing=(), errors=None):
        self.existing = set(existing)
        self.errors = dict(errors or {})
        self.created: list[FakeNewTopic] = []

    def list_topics(self, timeout):
        return SimpleNamespace(topics={t: None for t in self.existing})

    def create_topics(self, new_topics, operation_timeout):
        futures = {}
        for nt in new_topics:
            exc = self.errors.get(nt.topic)
            if exc is None:
                self.existing.add(nt.topic)
                self.created.append(nt)
            futures[nt.topic] = FakeFuture(exc)
        return futures


SPECS = [
    TopicSpec("scraped_items", "scraped-items"),
    TopicSpec("validation_failures", "validation_failures", 1, -1, {"retention.ms": "1209600000"}),
    TopicSpec("dead_letter", "scraped-items-dlq", 1),
]


def test_fake_satisfies_the_trait_shape():
    admin: TopicAdmin = FakeTopicAdmin()
    assert callable(admin.list_topics) and callable(admin.create_topics)


def test_creates_missing_topics_with_their_settings():
    admin = FakeTopicAdmin(existing={"scraped-items"})
    result = ensure_topics(admin, SPECS, new_topic=FakeNewTopic)
    assert result == {"scraped-items": "exists", "validation_failures": "created", "scraped-items-dlq": "created"}
    vf = next(t for t in admin.created if t.topic == "validation_failures")
    assert vf.num_partitions == 1
    assert vf.config == {"retention.ms": "1209600000"}


def test_noop_when_everything_exists():
    admin = FakeTopicAdmin(existing={s.name for s in SPECS})
    assert set(ensure_topics(admin, SPECS, new_topic=FakeNewTopic).values()) == {"exists"}
    assert admin.created == []


def test_create_race_is_treated_as_exists_and_other_errors_are_reported():
    admin = FakeTopicAdmin(existing=(), errors={
        "scraped-items": Exception("KafkaError{code=TOPIC_ALREADY_EXISTS}"),
        "scraped-items-dlq": Exception("KafkaError{code=POLICY_VIOLATION}"),
    })
    result = ensure_topics(admin, SPECS, new_topic=FakeNewTopic)
    assert result["scraped-items"] == "exists"
    assert result["validation_failures"] == "created"
    assert result["scraped-items-dlq"].startswith("error: ")


def test_second_run_after_creation_is_a_noop():
    admin = FakeTopicAdmin()
    ensure_topics(admin, SPECS, new_topic=FakeNewTopic)
    admin.created.clear()
    assert set(ensure_topics(admin, SPECS, new_topic=FakeNewTopic).values()) == {"exists"}
    assert admin.created == []
