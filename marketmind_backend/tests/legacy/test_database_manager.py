"""Tests for database_manager.py. Run: python -m unittest test_database_manager -v"""

import os
import tempfile
import threading
import unittest

from database_manager import DatabaseError, DatabaseManager, seed_demo_data


class BaseCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = DatabaseManager(os.path.join(self.tmp.name, "test.db"))
        self.cid = self.db.add_campaign("حملة اختبار", "منتج", "جمهور", "مبيعات")

    def tearDown(self):
        self.tmp.cleanup()


class TestSchema(BaseCase):
    def test_all_tables_exist(self):
        with self.db._connect() as conn:
            names = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for t in ("campaigns", "posts", "analytics", "agent_memory", "system_logs"):
            self.assertIn(t, names)

    def test_init_is_idempotent(self):
        self.db.init_db()
        self.db.init_db()
        self.assertEqual(len(self.db.list_campaigns()), 1)

    def test_foreign_keys_enforced(self):
        with self.assertRaises(DatabaseError):
            self.db.add_post(9999, "X", "نص")
        with self.assertRaises(DatabaseError):
            self.db.add_analytics(9999, 10, 1)
        with self.assertRaises(DatabaseError):
            self.db.log_agent_step(9999, "step")


class TestCampaigns(BaseCase):
    def test_add_get_list(self):
        c = self.db.get_campaign(self.cid)
        self.assertEqual(c["name"], "حملة اختبار")
        self.assertEqual(c["status"], "Planning")
        self.assertIsNotNone(c["created_at"])
        self.assertEqual(len(self.db.list_campaigns()), 1)

    def test_name_required_and_invalid_status(self):
        with self.assertRaises(DatabaseError):
            self.db.add_campaign("   ")
        with self.assertRaises(DatabaseError):
            self.db.add_campaign("x", status="Bad")

    def test_update_status_and_filter(self):
        self.assertTrue(self.db.update_campaign_status(self.cid, "Active"))
        self.assertEqual(len(self.db.list_campaigns("Active")), 1)
        self.assertEqual(len(self.db.list_campaigns("Completed")), 0)
        self.assertFalse(self.db.update_campaign_status(9999, "Active"))

    def test_delete_cascades(self):
        pid = self.db.add_post(self.cid, "X", "نص")
        self.db.add_analytics(pid, 100, 5)
        self.db.log_agent_step(self.cid, "s")
        self.assertTrue(self.db.delete_campaign(self.cid))
        self.assertIsNone(self.db.get_post(pid))
        self.assertEqual(self.db.get_post_analytics(pid), [])
        self.assertEqual(self.db.get_agent_memory(self.cid), [])


class TestPosts(BaseCase):
    def test_add_and_platform_normalization(self):
        pid = self.db.add_post(self.cid, "twitter", "نص")
        post = self.db.get_post(pid)
        self.assertEqual(post["platform"], "X")
        self.assertEqual(post["status"], "Draft")
        with self.assertRaises(DatabaseError):
            self.db.add_post(self.cid, "LinkedIn", "نص")   # TikTok became supported on 2026-12-15

    def test_duplicate_post_returns_same_id(self):
        a = self.db.add_post(self.cid, "Facebook", "نفس النص", scheduled_at="2026-12-01 10:00:00")
        b = self.db.add_post(self.cid, "Facebook", "نفس النص", scheduled_at="2026-12-01 10:00:00")
        self.assertEqual(a, b)
        c = self.db.add_post(self.cid, "Facebook", "نفس النص", scheduled_at="2026-12-01 10:00:00",
                             allow_duplicate=True)
        self.assertNotEqual(a, c)
        self.assertEqual(len(self.db.get_posts_by_campaign(self.cid)), 2)

    def test_cannot_create_as_published(self):
        with self.assertRaises(DatabaseError):
            self.db.add_post(self.cid, "X", "نص", status="Published")

    def test_publish_only_once(self):
        pid = self.db.add_post(self.cid, "X", "نص", status="Scheduled")
        self.assertTrue(self.db.mark_post_published(pid))
        self.assertFalse(self.db.mark_post_published(pid))
        self.assertTrue(self.db.is_post_published(pid))
        self.assertIsNotNone(self.db.get_post(pid)["published_at"])

    def test_published_post_is_locked(self):
        pid = self.db.add_post(self.cid, "X", "نص")
        self.db.mark_post_published(pid)
        self.assertFalse(self.db.update_post_status(pid, "Failed"))
        self.assertFalse(self.db.update_post_status(pid, "Draft"))
        self.assertFalse(self.db.schedule_post(pid, "2030-01-01 00:00:00"))
        self.assertEqual(self.db.get_post(pid)["status"], "Published")

    def test_concurrent_publish_only_one_wins(self):
        pid = self.db.add_post(self.cid, "X", "نص", status="Scheduled")
        results = []
        threads = [threading.Thread(target=lambda: results.append(self.db.mark_post_published(pid)))
                   for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(results.count(True), 1)

    def test_schedule_and_due_posts(self):
        p1 = self.db.add_post(self.cid, "X", "قديم")
        p2 = self.db.add_post(self.cid, "X", "مستقبلي")
        self.db.schedule_post(p1, "2026-01-01 10:00:00")
        self.db.schedule_post(p2, "2099-01-01 10:00:00")
        due = [p["id"] for p in self.db.get_due_posts()]
        self.assertEqual(due, [p1])
        self.assertEqual([p["id"] for p in self.db.get_due_posts("2100-01-01 00:00:00")], [p1, p2])

    def test_failed_logs_error_and_can_retry(self):
        pid = self.db.add_post(self.cid, "X", "نص", status="Scheduled")
        self.assertTrue(self.db.mark_post_failed(pid, "API down"))
        self.assertEqual(self.db.get_post(pid)["status"], "Failed")
        self.assertTrue(any("API down" in e["message"] for e in self.db.get_errors()))
        self.assertTrue(self.db.schedule_post(pid, "2099-01-01 00:00:00"))
        self.assertEqual(self.db.get_post(pid)["status"], "Scheduled")

    def test_filter_by_status(self):
        self.db.add_post(self.cid, "X", "a")
        self.db.add_post(self.cid, "X", "b", status="Scheduled")
        self.assertEqual(len(self.db.get_posts_by_campaign(self.cid, "Draft")), 1)


class TestAnalytics(BaseCase):
    def setUp(self):
        super().setUp()
        self.pid = self.db.add_post(self.cid, "Instagram", "نص")

    def test_engagement_rate_auto(self):
        self.db.add_analytics(self.pid, impressions=1000, clicks=50)
        self.assertEqual(self.db.get_latest_analytics(self.pid)["engagement_rate"], 5.0)

    def test_zero_impressions_no_crash(self):
        self.db.add_analytics(self.pid, impressions=0, clicks=0)
        self.assertEqual(self.db.get_latest_analytics(self.pid)["engagement_rate"], 0.0)

    def test_negative_values_rejected(self):
        with self.assertRaises(DatabaseError):
            self.db.add_analytics(self.pid, impressions=-1)

    def test_arabic_sentiment_roundtrip_and_stored_readable(self):
        sentiment = {"positive": 3, "negative": 1, "neutral": 0, "top_complaints": ["الشحن بطيء"]}
        self.db.add_analytics(self.pid, 100, 10, sentiment_analysis=sentiment)
        self.assertEqual(self.db.get_latest_analytics(self.pid)["sentiment_analysis"], sentiment)
        with self.db._connect() as conn:
            raw = conn.execute("SELECT sentiment_analysis FROM analytics").fetchone()[0]
        self.assertIn("الشحن بطيء", raw)  # not \u escaped

    def test_json_string_accepted(self):
        self.db.add_analytics(self.pid, 10, 1, sentiment_analysis='{"positive": 1}')
        self.assertEqual(self.db.get_latest_analytics(self.pid)["sentiment_analysis"], {"positive": 1})

    def test_history_and_latest(self):
        self.db.add_analytics(self.pid, 100, 1, recorded_at="2026-01-01 10:00:00")
        self.db.add_analytics(self.pid, 200, 4, recorded_at="2026-01-02 10:00:00")
        self.assertEqual(len(self.db.get_post_analytics(self.pid)), 2)
        self.assertEqual(self.db.get_latest_analytics(self.pid)["impressions"], 200)
        self.assertIsNone(self.db.get_latest_analytics(9999))


class TestAgentMemory(BaseCase):
    def test_log_and_read_with_dicts(self):
        self.db.log_agent_step(self.cid, "Planning", {"a": "مدخل"}, {"b": "مخرج"}, "السبب")
        self.db.log_agent_step(self.cid, "Optimization", "plain in", "plain out", "reason")
        mem = self.db.get_agent_memory(self.cid)
        self.assertEqual([m["step_name"] for m in mem], ["Planning", "Optimization"])
        self.assertEqual(mem[0]["agent_input"], {"a": "مدخل"})
        self.assertEqual(mem[0]["rationale"], "السبب")
        self.assertEqual(len(self.db.get_agent_memory(self.cid, step_name="Planning")), 1)
        self.assertEqual(len(self.db.get_agent_memory(self.cid, limit=1)), 1)
        self.assertEqual(self.db.get_last_agent_step(self.cid)["step_name"], "Optimization")

    def test_step_name_required(self):
        with self.assertRaises(DatabaseError):
            self.db.log_agent_step(self.cid, "")


class TestLogs(BaseCase):
    def test_levels_and_filters(self):
        self.db.log_info("LLM_Module", "ok")
        self.db.log_warning("Meta_API", "slow")
        self.db.log_error("Meta_API", "boom")
        self.assertEqual(len(self.db.get_logs(level="error")), 1)
        self.assertEqual(len(self.db.get_logs(component="Meta_API")), 2)

    def test_exception_object_and_bad_level(self):
        self.db.log_error("LLM_Module", ValueError("bad key"))
        self.assertIn("ValueError: bad key", self.db.get_errors()[0]["message"])
        self.db.log("weird", "C", "m")
        self.assertEqual(self.db.get_logs(component="C")[0]["level"], "INFO")

    def test_log_never_raises(self):
        broken = DatabaseManager(os.path.join(self.tmp.name, "b.db"))
        os.remove(broken.db_path)
        broken.db_path = os.path.join(self.tmp.name, "no_dir", "x.db")
        self.assertIsNone(broken.log_error("X", "y"))


class TestFullReport(BaseCase):
    def test_missing_campaign(self):
        self.assertIsNone(self.db.get_full_campaign_report(9999))

    def test_empty_campaign(self):
        r = self.db.get_full_campaign_report(self.cid)
        self.assertEqual(r["posts"], [])
        self.assertEqual(r["summary"]["total_posts"], 0)
        self.assertIsNone(r["summary"]["best_post_id"])

    def test_demo_report(self):
        cid = seed_demo_data(self.db)
        r = self.db.get_full_campaign_report(cid)
        s = r["summary"]
        self.assertEqual(s["total_posts"], 3)
        self.assertEqual(s["posts_by_status"]["Published"], 3)
        self.assertEqual(s["total_impressions"], 25000)
        self.assertEqual(s["total_clicks"], 1260)
        self.assertEqual(s["avg_engagement_rate"], 5.04)
        self.assertEqual(s["sentiment_totals"], {"positive": 73, "negative": 24, "neutral": 31})
        self.assertEqual(s["top_complaints"][0], "السعر مرتفع")
        self.assertEqual(s["best_post_id"], r["posts"][0]["id"])
        self.assertEqual(len(r["agent_memory"]), 3)
        self.assertIsNotNone(r["posts"][0]["analytics"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
