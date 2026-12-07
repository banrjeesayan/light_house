from contextlib import closing, contextmanager
from itertools import combinations
import json
from threading import Lock
from typing import NamedTuple
from uuid import UUID

from qdrant_client import QdrantClient, models

from .planning import ALLOWED_GROUPS, PERIODS
from .settings import STORES

# Bump the collection version when the vector feature layout changes.
COLLECTION = "episodic_cases_v1"
STORE_SCOPES = tuple("".join(group) for size in range(1, len(STORES) + 1)
                     for group in combinations(sorted(STORES), size))
PERIOD_KINDS = (*dict.fromkeys(PERIODS.values()), "fixed")
VECTOR_SIZE = len(ALLOWED_GROUPS) + len(PERIOD_KINDS) + len(STORE_SCOPES) + 6


def store_scope(stores):
    return "".join(sorted(set(stores)))


def plan_vector(plan):
    """Represent a verified analytics plan with weighted categorical features."""
    features = (
        (ALLOWED_GROUPS, plan["group"], 2.0),
        (PERIOD_KINDS, plan["period_kind"], 1.5),
        (STORE_SCOPES, store_scope(plan["stores"]), 2.0),
        ((False, True), plan["weekend"], 1.5),
        ((False, True), bool(plan.get("prior_start")), 1.0),
        ((False, True), plan.get("drivers", False), 1.0),
    )
    return [weight if candidate == value else 0.0
            for choices, value, weight in features for candidate in choices]


def match(field, value):
    return models.FieldCondition(key=field, match=models.MatchValue(value=value))


class CaseMatch(NamedTuple):
    id: str
    score: float


class EpisodeIndex:
    def __init__(self, client):
        self.client = client
        self.lock = Lock()
        if not client.collection_exists(COLLECTION):
            client.create_collection(COLLECTION, vectors_config=models.VectorParams(
                size=VECTOR_SIZE, distance=models.Distance.COSINE,
            ))

    def upsert(self, records):
        points = []
        for record in records:
            plan = json.loads(record["plan"])
            points.append(models.PointStruct(id=str(UUID(record["id"])), vector=plan_vector(plan), payload={
                "subject": record["subject"], "metric": plan["metric"], "scope": store_scope(plan["stores"]),
            }))
        if points:
            with self.lock:
                self.client.upsert(COLLECTION, points=points, wait=True)

    def search(self, subject, plan):
        requested = set(plan["stores"])
        allowed = [code for code in STORE_SCOPES if set(code).issubset(requested)]
        if not allowed:
            return []
        query_filter = models.Filter(must=[
            match("subject", subject),
            match("metric", plan["metric"]),
            models.FieldCondition(key="scope", match=models.MatchAny(any=allowed)),
        ])
        with self.lock:
            response = self.client.query_points(COLLECTION, query=plan_vector(plan), query_filter=query_filter,
                                                limit=8, with_payload=False)
        return [CaseMatch(UUID(str(point.id)).hex, point.score) for point in response.points]

    def ids(self):
        result = set()
        offset = None
        with self.lock:
            while True:
                points, offset = self.client.scroll(COLLECTION, offset=offset, limit=128, with_payload=False)
                result.update(UUID(str(point.id)).hex for point in points)
                if offset is None:
                    return result

    def delete_ids(self, ids):
        point_ids = [str(UUID(value)) for value in ids]
        with self.lock:
            for start in range(0, len(point_ids), 128):
                self.client.delete(COLLECTION, points_selector=point_ids[start:start + 128], wait=True)

    def delete_subject(self, subject):
        with self.lock:
            selector = models.FilterSelector(filter=models.Filter(must=[match("subject", subject)]))
            self.client.delete(COLLECTION, points_selector=selector, wait=True)


@contextmanager
def open_index(path):
    with closing(QdrantClient(path=str(path), force_disable_check_same_thread=True)) as client:
        yield EpisodeIndex(client)
