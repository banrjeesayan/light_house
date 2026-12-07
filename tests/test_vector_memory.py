from uuid import uuid4

import pytest

from app import memory, storage
from app.planning import plan_from_question
from app.settings import Denied, USERS, canonical
from app.vector_memory import open_index


def test_vector_retrieval_backfills_isolates_and_deletes_cases(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA", tmp_path)
    storage.initialize()
    owner, manager = USERS["rao"], USERS["manager-b"]
    plan, _ = plan_from_question("Show sales by category at Store B last week", owner)
    legacy_id, unrelated_id, other_store_id, manager_id = (uuid4().hex for _ in range(4))
    with storage.database(write=True) as db:
        db.execute("INSERT INTO episodes VALUES(?,?,?,?,?,?)", (
            legacy_id, owner.namespace, "Legacy Store B case", canonical(plan), "[]", storage.now(),
        ))

    path = tmp_path / "memory_vectors"
    with open_index(path) as index:
        memory.sync_index(index)
        memory.episode(index, owner, unrelated_id, {**plan, "group": "product"}, [])
        memory.episode(index, owner, other_store_id, {**plan, "stores": ["C"]}, [])
        memory.episode(index, manager, manager_id, plan, [])
        memory.episode(index, manager, manager_id, plan, [])

        assert [point.id for point in index.search(owner.namespace, plan)] == [legacy_id, unrelated_id]
        best = memory.retrieve(index, owner, plan)
        assert best["id"] == legacy_id and best["source"] == "Qdrant"
        assert best["similarity"] == pytest.approx(1.0)
        assert memory.retrieve(index, manager, plan)["id"] == manager_id
        assert len(index.ids()) == 4
        with pytest.raises(Denied):
            memory.retrieve(index, manager, {**plan, "stores": ["C"]})

    with open_index(path) as restarted:
        assert memory.retrieve(restarted, owner, plan)["id"] == legacy_id
        with storage.database(write=True) as db:
            db.execute("DELETE FROM episodes WHERE id=?", (legacy_id,))
        assert memory.retrieve(restarted, owner, plan)["id"] == unrelated_id
        memory.sync_index(restarted)
        assert legacy_id not in restarted.ids()
        memory.clear_memory(restarted, owner)
        assert restarted.ids() == {manager_id}
        assert not memory.list_memory(owner)

    with open_index(path) as restarted:
        memory.sync_index(restarted)
        assert memory.retrieve(restarted, owner, plan) is None
        assert memory.retrieve(restarted, manager, plan)["id"] == manager_id
