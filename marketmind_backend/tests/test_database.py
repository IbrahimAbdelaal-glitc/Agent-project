import sqlite3

import pytest

from app.db.database_manager import DatabaseManager, seed_demo_data
from app.db.repository import MarketMindRepository


def test_migration_preserves_existing_data_and_is_idempotent(tmp_path):
    path = str(tmp_path / "legacy.db")
    cid = seed_demo_data(DatabaseManager(path))
    before = DatabaseManager(path).get_full_campaign_report(cid)

    repo = MarketMindRepository(path)
    assert repo.applied_migrations() == [1, 2, 3, 4]
    assert MarketMindRepository(path).applied_migrations() == [1, 2, 3, 4]  # re-running changes nothing

    after = repo.get_full_campaign_report(cid)
    assert after["summary"]["total_posts"] == before["summary"]["total_posts"]
    assert [p["content"] for p in after["posts"]] == [p["content"] for p in before["posts"]]
    assert repo.get_campaign_for("default", cid)["name"] == before["campaign"]["name"]


def test_legacy_rows_keep_old_behaviour(tmp_path):
    repo = MarketMindRepository(str(tmp_path / "x.db"))
    cid = repo.add_campaign("Legacy")
    pid = repo.add_post(cid, "Instagram", "legacy post")  # approval_status NULL
    assert repo.schedule_post(pid, "2026-12-20 10:00:00")  # team method still works for legacy rows


def test_trigger_blocks_scheduling_unapproved_posts(tmp_path):
    repo = MarketMindRepository(str(tmp_path / "x.db"))
    cid = repo.create_campaign("u1", {"name": "C", "platform": "Instagram"})
    pid = repo.add_generated_post(cid, {"platform": "Instagram", "caption": "Hi", "hashtags": ["#a"],
                                        "suggested_publish_time": "2026-12-20T10:00:00Z"})
    # even the team's unguarded schedule_post() is stopped by the database
    with pytest.raises(sqlite3.IntegrityError):
        repo.schedule_post(pid, "2026-12-20 10:00:00")
    assert not repo.schedule_approved_post(pid, "2026-12-20 10:00:00")
    repo.review_post(pid, "approve")
    assert repo.schedule_approved_post(pid, "2026-12-20 10:00:00")


def test_owner_isolation(tmp_path):
    repo = MarketMindRepository(str(tmp_path / "x.db"))
    cid = repo.create_campaign("alice", {"name": "A"})
    assert repo.get_campaign_for("alice", cid)
    assert repo.get_campaign_for("bob", cid) is None
    assert repo.list_campaigns_for("bob") == []


def test_publish_attempt_unique_per_post_and_mode(tmp_path):
    repo = MarketMindRepository(str(tmp_path / "x.db"))
    cid = repo.create_campaign("u", {"name": "A"})
    pid = repo.add_generated_post(cid, {"platform": "Facebook", "caption": "x", "hashtags": []})
    a1 = repo.begin_publish_attempt(pid, "Facebook", "live", {})
    assert a1 is not None
    assert repo.begin_publish_attempt(pid, "Facebook", "live", {}) is None  # in flight
    repo.finish_publish_attempt(a1, False, error="boom")
    a2 = repo.begin_publish_attempt(pid, "Facebook", "live", {})  # failed attempts may be retried
    repo.finish_publish_attempt(a2, True)
    assert repo.begin_publish_attempt(pid, "Facebook", "live", {}) is None  # succeeded: never again
