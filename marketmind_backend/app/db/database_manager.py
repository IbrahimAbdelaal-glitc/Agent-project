"""
MarketMind AI - Part 9: Database, Memory & Logging (SQLite)

All database access goes through the DatabaseManager class.
Tables: campaigns, posts, analytics, agent_memory, system_logs.
Timestamps are stored in UTC as "YYYY-MM-DD HH:MM:SS".

Usage:
    from database_manager import DatabaseManager

    db = DatabaseManager("marketmind.db")
    campaign_id = db.add_campaign("Winter Sale", "Jacket", "Youth 18-30", "Increase sales")
    post_id = db.add_post(campaign_id, "Instagram", "Post text #winter")
    db.mark_post_published(post_id)
    db.add_analytics(post_id, impressions=1000, clicks=50,
                     sentiment_analysis={"positive": 8, "negative": 2, "neutral": 5})
    report = db.get_full_campaign_report(campaign_id)
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Iterator, List, Optional

DEFAULT_DB_PATH = "marketmind.db"

CAMPAIGN_STATUSES = ("Planning", "Active", "Completed")
POST_STATUSES = ("Draft", "Scheduled", "Published", "Failed")
PLATFORMS = ("Facebook", "Instagram", "X", "TikTok")
LOG_LEVELS = ("INFO", "WARNING", "ERROR")

_PLATFORM_ALIASES = {
    "facebook": "Facebook",
    "fb": "Facebook",
    "instagram": "Instagram",
    "ig": "Instagram",
    "x": "X",
    "twitter": "X",
    "tiktok": "TikTok",
}


class DatabaseError(Exception):
    """Raised for invalid input or failed database operations."""


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _to_ts(value: Optional[Any]) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            value = value.astimezone(timezone.utc)
        return value.strftime("%Y-%m-%d %H:%M:%S")
    return str(value)


def _dump_json(data: Any) -> str:
    # ensure_ascii=False keeps Arabic text readable in the database
    return json.dumps(data, ensure_ascii=False, default=str)


def _load_json(text: Optional[str]) -> Any:
    if not text:
        return None
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return text


SCHEMA = f"""
CREATE TABLE IF NOT EXISTS campaigns (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    name                 TEXT NOT NULL,
    product_description  TEXT,
    target_audience      TEXT,
    goal                 TEXT,
    status               TEXT NOT NULL DEFAULT 'Planning'
                         CHECK (status IN {CAMPAIGN_STATUSES}),
    created_at           DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS posts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    campaign_id   INTEGER NOT NULL,
    platform      TEXT NOT NULL,
    content       TEXT NOT NULL,
    media_url     TEXT,
    status        TEXT NOT NULL DEFAULT 'Draft'
                  CHECK (status IN {POST_STATUSES}),
    scheduled_at  DATETIME,
    published_at  DATETIME,
    FOREIGN KEY (campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS analytics (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    post_id             INTEGER NOT NULL,
    impressions         INTEGER NOT NULL DEFAULT 0,
    clicks              INTEGER NOT NULL DEFAULT 0,
    engagement_rate     REAL NOT NULL DEFAULT 0.0,
    sentiment_analysis  TEXT,
    recorded_at         DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (post_id) REFERENCES posts(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS agent_memory (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    campaign_id   INTEGER NOT NULL,
    step_name     TEXT NOT NULL,
    agent_input   TEXT,
    agent_output  TEXT,
    rationale     TEXT,
    timestamp     DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS system_logs (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    level      TEXT NOT NULL CHECK (level IN {LOG_LEVELS}),
    component  TEXT NOT NULL,
    message    TEXT NOT NULL,
    timestamp  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_posts_campaign   ON posts(campaign_id);
CREATE INDEX IF NOT EXISTS idx_posts_status     ON posts(status, scheduled_at);
CREATE INDEX IF NOT EXISTS idx_analytics_post   ON analytics(post_id, recorded_at);
CREATE INDEX IF NOT EXISTS idx_memory_campaign  ON agent_memory(campaign_id, timestamp);
CREATE INDEX IF NOT EXISTS idx_logs_level       ON system_logs(level, timestamp);
"""


class DatabaseManager:
    def __init__(self, db_path: str = DEFAULT_DB_PATH) -> None:
        self.db_path = db_path
        self.init_db()

    # Connection handling

    def get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        # Commit on success, rollback on error, always close
        conn = self.get_connection()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(SCHEMA)
        try:
            with self._connect() as conn:
                conn.execute("PRAGMA journal_mode = WAL")
        except sqlite3.Error:
            pass

    # Validation helpers

    @staticmethod
    def _check_status(value: str, allowed: tuple, kind: str) -> str:
        if value not in allowed:
            raise DatabaseError(f"Invalid {kind} status '{value}'. Allowed: {', '.join(allowed)}")
        return value

    @staticmethod
    def _normalize_platform(platform: str) -> str:
        canon = _PLATFORM_ALIASES.get(str(platform).strip().lower())
        if canon is None:
            raise DatabaseError(f"Unsupported platform '{platform}'. Allowed: {', '.join(PLATFORMS)}")
        return canon

    # Campaigns

    def add_campaign(
        self,
        name: str,
        product_description: str = "",
        target_audience: str = "",
        goal: str = "",
        status: str = "Planning",
    ) -> int:
        if not name or not str(name).strip():
            raise DatabaseError("Campaign name is required.")
        self._check_status(status, CAMPAIGN_STATUSES, "campaign")
        with self._connect() as conn:
            cur = conn.execute(
                """INSERT INTO campaigns
                   (name, product_description, target_audience, goal, status, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (name.strip(), product_description, target_audience, goal, status, _now()),
            )
            campaign_id = cur.lastrowid
        self.log_info("Database", f"Campaign created (id={campaign_id}, name='{name}')")
        return campaign_id

    def get_campaign(self, campaign_id: int) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM campaigns WHERE id = ?", (campaign_id,)).fetchone()
        return dict(row) if row else None

    def list_campaigns(self, status: Optional[str] = None) -> List[Dict[str, Any]]:
        sql, params = "SELECT * FROM campaigns", ()
        if status:
            self._check_status(status, CAMPAIGN_STATUSES, "campaign")
            sql, params = sql + " WHERE status = ?", (status,)
        sql += " ORDER BY created_at DESC, id DESC"
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(sql, params).fetchall()]

    def update_campaign_status(self, campaign_id: int, status: str) -> bool:
        self._check_status(status, CAMPAIGN_STATUSES, "campaign")
        with self._connect() as conn:
            cur = conn.execute("UPDATE campaigns SET status = ? WHERE id = ?", (status, campaign_id))
            changed = cur.rowcount > 0
        if changed:
            self.log_info("Database", f"Campaign {campaign_id} status -> {status}")
        return changed

    def delete_campaign(self, campaign_id: int) -> bool:
        # Posts, analytics and agent memory are removed by ON DELETE CASCADE
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM campaigns WHERE id = ?", (campaign_id,))
            deleted = cur.rowcount > 0
        if deleted:
            self.log_warning("Database", f"Campaign {campaign_id} deleted with all related data")
        return deleted

    # Posts

    def add_post(
        self,
        campaign_id: int,
        platform: str,
        content: str,
        media_url: Optional[str] = None,
        status: str = "Draft",
        scheduled_at: Optional[Any] = None,
        allow_duplicate: bool = False,
    ) -> int:
        # If the same campaign/platform/content/schedule already exists,
        # the existing post id is returned instead of inserting a copy.
        if not content or not str(content).strip():
            raise DatabaseError("Post content is required.")
        platform = self._normalize_platform(platform)
        self._check_status(status, POST_STATUSES, "post")
        if status == "Published":
            raise DatabaseError("Use mark_post_published() to publish a post.")
        scheduled = _to_ts(scheduled_at)

        duplicate = False
        try:
            with self._connect() as conn:
                if not allow_duplicate:
                    existing = conn.execute(
                        """SELECT id FROM posts
                           WHERE campaign_id = ? AND platform = ? AND content = ?
                             AND COALESCE(scheduled_at, '') = COALESCE(?, '')""",
                        (campaign_id, platform, content, scheduled),
                    ).fetchone()
                    if existing:
                        post_id = existing["id"]
                        duplicate = True

                if not duplicate:
                    cur = conn.execute(
                        """INSERT INTO posts
                           (campaign_id, platform, content, media_url, status, scheduled_at)
                           VALUES (?, ?, ?, ?, ?, ?)""",
                        (campaign_id, platform, content, media_url, status, scheduled),
                    )
                    post_id = cur.lastrowid
        except sqlite3.IntegrityError as exc:
            raise DatabaseError(f"Cannot add post: campaign {campaign_id} does not exist.") from exc

        if duplicate:
            self.log_warning("Database", f"Duplicate post ignored; existing id={post_id}")
        else:
            self.log_info("Database", f"Post created (id={post_id}, platform={platform}, status={status})")
        return post_id

    def get_post(self, post_id: int) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM posts WHERE id = ?", (post_id,)).fetchone()
        return dict(row) if row else None

    def get_posts_by_campaign(
        self, campaign_id: int, status: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        sql, params = "SELECT * FROM posts WHERE campaign_id = ?", [campaign_id]
        if status:
            self._check_status(status, POST_STATUSES, "post")
            sql += " AND status = ?"
            params.append(status)
        sql += " ORDER BY COALESCE(scheduled_at, '9999'), id"
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(sql, params).fetchall()]

    def get_due_posts(self, now: Optional[Any] = None) -> List[Dict[str, Any]]:
        # Scheduled posts whose publish time has arrived (used by the scheduler)
        now_ts = _to_ts(now) or _now()
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT * FROM posts
                   WHERE status = 'Scheduled' AND scheduled_at IS NOT NULL AND scheduled_at <= ?
                   ORDER BY scheduled_at, id""",
                (now_ts,),
            ).fetchall()
        return [dict(r) for r in rows]

    def schedule_post(self, post_id: int, scheduled_at: Any) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                """UPDATE posts SET status = 'Scheduled', scheduled_at = ?
                   WHERE id = ? AND status IN ('Draft', 'Scheduled', 'Failed')""",
                (_to_ts(scheduled_at), post_id),
            )
            changed = cur.rowcount > 0
        if changed:
            self.log_info("Database", f"Post {post_id} scheduled for {_to_ts(scheduled_at)}")
        else:
            self.log_warning("Database", f"schedule_post ignored for post {post_id} (missing or already published)")
        return changed

    def update_post_status(self, post_id: int, status: str) -> bool:
        # A published post can never change again; use mark_post_published() to publish
        self._check_status(status, POST_STATUSES, "post")
        if status == "Published":
            return self.mark_post_published(post_id)
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE posts SET status = ? WHERE id = ? AND status != 'Published'",
                (status, post_id),
            )
            changed = cur.rowcount > 0
        if changed:
            self.log_info("Database", f"Post {post_id} status -> {status}")
        else:
            self.log_warning("Database", f"Status change to {status} refused for post {post_id}")
        return changed

    def mark_post_published(self, post_id: int, published_at: Optional[Any] = None) -> bool:
        # Atomic update: returns True only for the call that actually changed the status.
        # Publish to the platform only when this returns True, to avoid duplicate posting.
        with self._connect() as conn:
            cur = conn.execute(
                """UPDATE posts SET status = 'Published', published_at = ?
                   WHERE id = ? AND status != 'Published'""",
                (_to_ts(published_at) or _now(), post_id),
            )
            changed = cur.rowcount > 0
        if changed:
            self.log_info("Database", f"Post {post_id} marked as Published")
        else:
            self.log_warning("Database", f"Post {post_id} NOT re-published (missing or already published)")
        return changed

    def mark_post_failed(self, post_id: int, error_message: str = "") -> bool:
        changed = self.update_post_status(post_id, "Failed")
        if changed:
            self.log_error("Publisher", f"Post {post_id} failed: {error_message or 'unknown error'}")
        return changed

    def is_post_published(self, post_id: int) -> bool:
        post = self.get_post(post_id)
        return bool(post and post["status"] == "Published")

    # Analytics

    @staticmethod
    def calculate_engagement_rate(impressions: int, clicks: int) -> float:
        # clicks / impressions * 100
        if not impressions or impressions <= 0:
            return 0.0
        return round(clicks / impressions * 100, 2)

    def add_analytics(
        self,
        post_id: int,
        impressions: int = 0,
        clicks: int = 0,
        engagement_rate: Optional[float] = None,
        sentiment_analysis: Optional[Any] = None,
        recorded_at: Optional[Any] = None,
    ) -> int:
        # engagement_rate is calculated when omitted.
        # sentiment_analysis can be a dict/list or a JSON string. Expected keys:
        # positive, negative, neutral, top_complaints, sample_comments
        if impressions < 0 or clicks < 0:
            raise DatabaseError("impressions and clicks must be non-negative.")
        if engagement_rate is None:
            engagement_rate = self.calculate_engagement_rate(impressions, clicks)
        if sentiment_analysis is None or isinstance(sentiment_analysis, str):
            sentiment_json = sentiment_analysis
        else:
            sentiment_json = _dump_json(sentiment_analysis)

        try:
            with self._connect() as conn:
                cur = conn.execute(
                    """INSERT INTO analytics
                       (post_id, impressions, clicks, engagement_rate, sentiment_analysis, recorded_at)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (post_id, impressions, clicks, engagement_rate, sentiment_json,
                     _to_ts(recorded_at) or _now()),
                )
                analytics_id = cur.lastrowid
        except sqlite3.IntegrityError as exc:
            raise DatabaseError(f"Cannot add analytics: post {post_id} does not exist.") from exc

        self.log_info("Database", f"Analytics recorded (id={analytics_id}, post={post_id})")
        return analytics_id

    @staticmethod
    def _analytics_row(row: sqlite3.Row) -> Dict[str, Any]:
        data = dict(row)
        data["sentiment_analysis"] = _load_json(data.get("sentiment_analysis"))
        return data

    def get_post_analytics(self, post_id: int) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM analytics WHERE post_id = ? ORDER BY recorded_at, id", (post_id,)
            ).fetchall()
        return [self._analytics_row(r) for r in rows]

    def get_latest_analytics(self, post_id: int) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM analytics WHERE post_id = ? ORDER BY recorded_at DESC, id DESC LIMIT 1",
                (post_id,),
            ).fetchone()
        return self._analytics_row(row) if row else None

    def get_campaign_analytics(self, campaign_id: int) -> List[Dict[str, Any]]:
        # Latest analytics snapshot of every post in the campaign
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT a.*, p.platform, p.content
                   FROM analytics a
                   JOIN posts p ON p.id = a.post_id
                   WHERE p.campaign_id = ?
                     AND a.id = (SELECT MAX(a2.id) FROM analytics a2 WHERE a2.post_id = a.post_id)
                   ORDER BY a.engagement_rate DESC, a.id""",
                (campaign_id,),
            ).fetchall()
        return [self._analytics_row(r) for r in rows]

    # Agent memory

    @staticmethod
    def _memory_row(row: sqlite3.Row) -> Dict[str, Any]:
        item = dict(row)
        for key in ("agent_input", "agent_output"):
            if item[key]:
                item[key] = _load_json(item[key])
        return item

    def log_agent_step(
        self,
        campaign_id: int,
        step_name: str,
        agent_input: Any = None,
        agent_output: Any = None,
        rationale: str = "",
    ) -> int:
        # Dicts and lists are stored as JSON automatically
        if not step_name:
            raise DatabaseError("step_name is required.")

        def _txt(value: Any) -> Optional[str]:
            if value is None or isinstance(value, str):
                return value
            return _dump_json(value)

        try:
            with self._connect() as conn:
                cur = conn.execute(
                    """INSERT INTO agent_memory
                       (campaign_id, step_name, agent_input, agent_output, rationale, timestamp)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (campaign_id, step_name, _txt(agent_input), _txt(agent_output), rationale, _now()),
                )
                return cur.lastrowid
        except sqlite3.IntegrityError as exc:
            raise DatabaseError(f"Cannot log step: campaign {campaign_id} does not exist.") from exc

    def get_agent_memory(
        self, campaign_id: int, step_name: Optional[str] = None, limit: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        sql, params = "SELECT * FROM agent_memory WHERE campaign_id = ?", [campaign_id]
        if step_name:
            sql += " AND step_name = ?"
            params.append(step_name)
        sql += " ORDER BY timestamp, id"
        if limit:
            sql += " LIMIT ?"
            params.append(int(limit))
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._memory_row(r) for r in rows]

    def get_last_agent_step(self, campaign_id: int, step_name: Optional[str] = None) -> Optional[Dict[str, Any]]:
        sql, params = "SELECT * FROM agent_memory WHERE campaign_id = ?", [campaign_id]
        if step_name:
            sql += " AND step_name = ?"
            params.append(step_name)
        sql += " ORDER BY timestamp DESC, id DESC LIMIT 1"
        with self._connect() as conn:
            row = conn.execute(sql, params).fetchone()
        return self._memory_row(row) if row else None

    # System logs

    def log(self, level: str, component: str, message: str) -> Optional[int]:
        # Never raises, so logging cannot break the application
        level = str(level).upper()
        if level not in LOG_LEVELS:
            level = "INFO"
        try:
            with self._connect() as conn:
                cur = conn.execute(
                    "INSERT INTO system_logs (level, component, message, timestamp) VALUES (?, ?, ?, ?)",
                    (level, component or "Unknown", str(message), _now()),
                )
                return cur.lastrowid
        except sqlite3.Error:
            return None

    def log_info(self, component: str, message: str) -> Optional[int]:
        return self.log("INFO", component, message)

    def log_warning(self, component: str, message: str) -> Optional[int]:
        return self.log("WARNING", component, message)

    def log_error(self, component: str, message: Any) -> Optional[int]:
        # message can also be an Exception object
        if isinstance(message, BaseException):
            message = f"{type(message).__name__}: {message}"
        return self.log("ERROR", component, message)

    def get_logs(
        self,
        level: Optional[str] = None,
        component: Optional[str] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        sql, params, where = "SELECT * FROM system_logs", [], []
        if level:
            where.append("level = ?")
            params.append(str(level).upper())
        if component:
            where.append("component = ?")
            params.append(component)
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(int(limit))
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(sql, params).fetchall()]

    def get_errors(self, limit: int = 50) -> List[Dict[str, Any]]:
        return self.get_logs(level="ERROR", limit=limit)

    # Full report (used by the dashboard)

    def get_full_campaign_report(self, campaign_id: int) -> Optional[Dict[str, Any]]:
        # Returns {"campaign", "posts", "agent_memory", "summary"}, or None if not found.
        # Each post includes its latest analytics under the "analytics" key.
        campaign = self.get_campaign(campaign_id)
        if campaign is None:
            return None

        posts = self.get_posts_by_campaign(campaign_id)
        latest = {a["post_id"]: a for a in self.get_campaign_analytics(campaign_id)}
        for post in posts:
            post["analytics"] = latest.get(post["id"])

        posts_by_status = {s: 0 for s in POST_STATUSES}
        for p in posts:
            posts_by_status[p["status"]] += 1

        total_impr = sum(a["impressions"] for a in latest.values())
        total_clicks = sum(a["clicks"] for a in latest.values())
        sentiment_totals = {"positive": 0, "negative": 0, "neutral": 0}
        complaints: Dict[str, int] = {}
        for a in latest.values():
            s = a.get("sentiment_analysis")
            if isinstance(s, dict):
                for key in sentiment_totals:
                    value = s.get(key, 0)
                    if isinstance(value, (int, float)):
                        sentiment_totals[key] += int(value)
                for c in s.get("top_complaints", []) or []:
                    complaints[str(c)] = complaints.get(str(c), 0) + 1

        best = max(latest.values(), key=lambda a: a["engagement_rate"], default=None)

        summary = {
            "total_posts": len(posts),
            "posts_by_status": posts_by_status,
            "total_impressions": total_impr,
            "total_clicks": total_clicks,
            "avg_engagement_rate": self.calculate_engagement_rate(total_impr, total_clicks),
            "sentiment_totals": sentiment_totals,
            "top_complaints": sorted(complaints, key=complaints.get, reverse=True),
            "best_post_id": best["post_id"] if best else None,
        }

        return {
            "campaign": campaign,
            "posts": posts,
            "agent_memory": self.get_agent_memory(campaign_id),
            "summary": summary,
        }


def seed_demo_data(db: DatabaseManager) -> int:
    # Inserts a sample campaign with posts, analytics and agent steps
    cid = db.add_campaign(
        name="إطلاق جاكيت الشتاء الجديد",
        product_description="جاكيت شتوي مقاوم للمطر بخامة عالية الجودة وألوان متعددة",
        target_audience="شباب وفتيات من 18 إلى 35 سنة في مصر والخليج",
        goal="زيادة المبيعات 25% خلال شهر",
        status="Active",
    )
    db.log_agent_step(
        cid, "Strategy_Planning",
        {"product": "جاكيت شتوي", "goal": "زيادة المبيعات"},
        {"channels": ["Instagram", "Facebook", "X"], "kpis": ["engagement_rate", "clicks"]},
        "الجمهور المستهدف نشط على إنستجرام مساءً فتم التركيز عليه كمنصة رئيسية.",
    )
    posts = [
        ("Instagram", "الشتا جه، خصم 30% على الجاكيتات لفترة محدودة! #جاكيت #شتاء #خصومات", "2026-11-20 19:00:00"),
        ("Facebook", "جاكيت يقاوم المطر ويحافظ على دفئك طول الموسم. اطلبه الآن واستلمه خلال 48 ساعة.", "2026-11-21 20:00:00"),
        ("X", "برد الشتا مش هيوقفك، جاكيتات جديدة بأسعار تنافسية #شتاء", "2026-11-22 12:00:00"),
    ]
    post_ids = [db.add_post(cid, p, c, scheduled_at=t, status="Scheduled") for p, c, t in posts]
    db.log_agent_step(cid, "Content_Generation", {"variants": 3}, {"post_ids": post_ids},
                      "تم توليد نسخة مناسبة لكل منصة بنبرة تناسب جمهورها.")

    metrics = [
        (post_ids[0], 12000, 840, {"positive": 45, "negative": 6, "neutral": 12,
                                    "top_complaints": ["السعر مرتفع"],
                                    "sample_comments": ["الجاكيت حلو جداً", "السعر غالي شوية"]}),
        (post_ids[1], 8000, 320, {"positive": 20, "negative": 15, "neutral": 10,
                                   "top_complaints": ["الشحن بطيء", "السعر مرتفع"],
                                   "sample_comments": ["الشحن اتأخر عليا"]}),
        (post_ids[2], 5000, 100, {"positive": 8, "negative": 3, "neutral": 9, "top_complaints": []}),
    ]
    for pid, impr, clk, sent in metrics:
        db.mark_post_published(pid)
        db.add_analytics(pid, impr, clk, sentiment_analysis=sent)
    db.log_agent_step(cid, "Optimization_Decision",
                      {"worst_post": post_ids[2]},
                      {"action": "نقل النشر على X إلى المساء وإضافة صورة"},
                      "تفاعل X أقل من باقي المنصات (2%) ويُرجح أن السبب توقيت النشر وغياب الوسائط.")
    db.log_error("Meta_API", "Rate limit reached (demo)")
    return cid


if __name__ == "__main__":
    import os
    import sys
    import tempfile

    # Windows consoles may default to cp1252 and fail on Arabic output
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass

    demo_path = os.path.join(tempfile.gettempdir(), "marketmind_demo.db")
    if os.path.exists(demo_path):
        os.remove(demo_path)
    manager = DatabaseManager(demo_path)
    campaign = seed_demo_data(manager)
    print(json.dumps(manager.get_full_campaign_report(campaign), ensure_ascii=False, indent=2))
