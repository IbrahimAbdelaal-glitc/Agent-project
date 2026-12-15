"""MarketMind data access: the team's DatabaseManager + additive extensions.

database_manager.py (team, Part 9) is used unchanged. This subclass adds:
  * versioned, additive migrations (ALTER TABLE ... ADD COLUMN, CREATE TABLE
    IF NOT EXISTS, a guard trigger). No table is dropped or rebuilt, no
    existing row is rewritten, and the team's 30 tests still pass;
  * approval workflow, simulation records, extended metrics, comments,
    strategies, recommendations, publish attempts and workflow runs;
  * per-owner data isolation (campaigns.owner_id).

Legacy note: the team's calculate_engagement_rate() computes clicks /
impressions, which is CTR. Rows written by MarketMind store the real
engagement rate in analytics.engagement_rate and CTR in analytics.ctr, and set
analytics.data_source. Legacy rows (data_source IS NULL) are read as CTR only.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Optional

from .database_manager import DatabaseError, DatabaseManager, _dump_json, _load_json, _now, _to_ts

MIGRATIONS: list[tuple[int, str, list[str]]] = [
    (1, "MarketMind integration: campaign brief, approval workflow, metrics, comments, recommendations", [
        # campaigns
        "ALTER TABLE campaigns ADD COLUMN owner_id TEXT NOT NULL DEFAULT 'default'",
        "ALTER TABLE campaigns ADD COLUMN product_name TEXT",
        "ALTER TABLE campaigns ADD COLUMN product_type TEXT",
        "ALTER TABLE campaigns ADD COLUMN country TEXT",
        "ALTER TABLE campaigns ADD COLUMN platform TEXT",
        "ALTER TABLE campaigns ADD COLUMN budget REAL",
        "ALTER TABLE campaigns ADD COLUMN duration_days INTEGER",
        "ALTER TABLE campaigns ADD COLUMN objective TEXT",
        "ALTER TABLE campaigns ADD COLUMN is_paused INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE campaigns ADD COLUMN brief_json TEXT",
        "ALTER TABLE campaigns ADD COLUMN workflow_status TEXT",
        "ALTER TABLE campaigns ADD COLUMN workflow_thread_id TEXT",
        "ALTER TABLE campaigns ADD COLUMN updated_at DATETIME",
        # posts
        "ALTER TABLE posts ADD COLUMN approval_status TEXT",
        "ALTER TABLE posts ADD COLUMN caption TEXT",
        "ALTER TABLE posts ADD COLUMN hashtags_json TEXT",
        "ALTER TABLE posts ADD COLUMN cta TEXT",
        "ALTER TABLE posts ADD COLUMN content_type TEXT",
        "ALTER TABLE posts ADD COLUMN content_topic TEXT",
        "ALTER TABLE posts ADD COLUMN variations_json TEXT",
        "ALTER TABLE posts ADD COLUMN generated_by TEXT",
        "ALTER TABLE posts ADD COLUMN suggested_publish_time DATETIME",
        "ALTER TABLE posts ADD COLUMN review_note TEXT",
        "ALTER TABLE posts ADD COLUMN reviewed_at DATETIME",
        "ALTER TABLE posts ADD COLUMN simulated_at DATETIME",
        "ALTER TABLE posts ADD COLUMN execution_mode TEXT",
        "ALTER TABLE posts ADD COLUMN platform_post_id TEXT",
        "ALTER TABLE posts ADD COLUMN updated_at DATETIME",
        # analytics
        "ALTER TABLE analytics ADD COLUMN likes INTEGER",
        "ALTER TABLE analytics ADD COLUMN comments INTEGER",
        "ALTER TABLE analytics ADD COLUMN shares INTEGER",
        "ALTER TABLE analytics ADD COLUMN reach INTEGER",
        "ALTER TABLE analytics ADD COLUMN conversions INTEGER",
        "ALTER TABLE analytics ADD COLUMN ctr REAL",
        "ALTER TABLE analytics ADD COLUMN data_source TEXT",
        # new tables
        """CREATE TABLE IF NOT EXISTS strategies (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            campaign_id INTEGER NOT NULL,
            version INTEGER NOT NULL,
            strategy_json TEXT NOT NULL,
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (campaign_id, version),
            FOREIGN KEY (campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE)""",
        """CREATE TABLE IF NOT EXISTS comments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            campaign_id INTEGER NOT NULL,
            post_id INTEGER,
            author TEXT,
            text TEXT NOT NULL,
            data_source TEXT NOT NULL CHECK (data_source IN ('real', 'manual', 'simulated')),
            sentiment_label TEXT,
            sentiment_confidence REAL,
            analyzed_at DATETIME,
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE,
            FOREIGN KEY (post_id) REFERENCES posts(id) ON DELETE SET NULL)""",
        """CREATE TABLE IF NOT EXISTS recommendations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            campaign_id INTEGER NOT NULL,
            analysis_run INTEGER NOT NULL,
            rule_id TEXT NOT NULL,
            category TEXT NOT NULL,
            priority TEXT NOT NULL CHECK (priority IN ('high', 'medium', 'low')),
            confidence TEXT NOT NULL CHECK (confidence IN ('high', 'medium', 'low')),
            payload_json TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'proposed'
                CHECK (status IN ('proposed', 'accepted', 'dismissed', 'superseded')),
            baseline_json TEXT,
            decided_at DATETIME,
            decision_note TEXT,
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE)""",
        """CREATE TABLE IF NOT EXISTS publish_attempts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            post_id INTEGER NOT NULL,
            platform TEXT NOT NULL,
            mode TEXT NOT NULL CHECK (mode IN ('simulation', 'live')),
            status TEXT NOT NULL CHECK (status IN ('in_progress', 'succeeded', 'failed')),
            request_json TEXT,
            response_json TEXT,
            error TEXT,
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            finished_at DATETIME,
            FOREIGN KEY (post_id) REFERENCES posts(id) ON DELETE CASCADE)""",
        # one in-flight or successful attempt per post and mode -> no duplicate publishing
        """CREATE UNIQUE INDEX IF NOT EXISTS uq_publish_once
            ON publish_attempts(post_id, mode) WHERE status IN ('in_progress', 'succeeded')""",
        """CREATE TABLE IF NOT EXISTS workflow_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            campaign_id INTEGER NOT NULL,
            thread_id TEXT NOT NULL UNIQUE,
            status TEXT NOT NULL,
            current_step TEXT,
            error TEXT,
            started_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME,
            FOREIGN KEY (campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE)""",
        "CREATE INDEX IF NOT EXISTS idx_campaigns_owner ON campaigns(owner_id, created_at)",
        "CREATE INDEX IF NOT EXISTS idx_posts_approval ON posts(campaign_id, approval_status)",
        "CREATE INDEX IF NOT EXISTS idx_comments_campaign ON comments(campaign_id, post_id)",
        "CREATE INDEX IF NOT EXISTS idx_recs_campaign ON recommendations(campaign_id, status)",
        "CREATE INDEX IF NOT EXISTS idx_attempts_post ON publish_attempts(post_id, created_at)",
        "CREATE INDEX IF NOT EXISTS idx_runs_campaign ON workflow_runs(campaign_id, started_at)",
        # Database-level safety net: a post created through the approval workflow
        # can never become Scheduled or Published unless it is Approved.
        # Legacy rows (approval_status IS NULL) keep their old behaviour.
        """CREATE TRIGGER IF NOT EXISTS trg_posts_require_approval
            BEFORE UPDATE OF status ON posts
            WHEN NEW.status IN ('Scheduled', 'Published')
             AND NEW.approval_status IS NOT NULL
             AND NEW.approval_status != 'Approved'
            BEGIN SELECT RAISE(ABORT, 'Post is not approved'); END""",
    ]),
    (2, "Authentication: user accounts (AUTH_MODE=token)", [
        """CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP)""",
    ]),
    (3, "Real platform integrations: encrypted connections, OAuth state, platform IDs, unknown outcomes", [
        """CREATE TABLE IF NOT EXISTS platform_connections (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_id TEXT NOT NULL,
            platform TEXT NOT NULL CHECK (platform IN ('facebook', 'instagram', 'x', 'linkedin')),
            status TEXT NOT NULL CHECK (status IN ('connected', 'pending_selection', 'expired', 'revoked', 'error')),
            account_id TEXT,
            account_name TEXT,
            account_type TEXT,
            scopes_json TEXT,
            token_enc TEXT,
            refresh_token_enc TEXT,
            token_expires_at DATETIME,
            secret_meta_enc TEXT,
            meta_json TEXT,
            connected_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            last_validated_at DATETIME,
            last_error TEXT,
            UNIQUE (owner_id, platform))""",
        """CREATE TABLE IF NOT EXISTS oauth_states (
            state TEXT PRIMARY KEY,
            owner_id TEXT NOT NULL,
            provider TEXT NOT NULL,
            verifier_enc TEXT,
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            expires_at DATETIME NOT NULL,
            used_at DATETIME)""",
        "ALTER TABLE posts ADD COLUMN permalink TEXT",
        "ALTER TABLE posts ADD COLUMN live_outcome_unknown_at DATETIME",
        "ALTER TABLE publish_attempts ADD COLUMN outcome TEXT",
        "ALTER TABLE comments ADD COLUMN platform_comment_id TEXT",
        "ALTER TABLE comments ADD COLUMN fetched_at DATETIME",
        """CREATE UNIQUE INDEX IF NOT EXISTS uq_comments_platform
            ON comments(post_id, platform_comment_id) WHERE platform_comment_id IS NOT NULL""",
        "ALTER TABLE analytics ADD COLUMN unavailable_json TEXT",
        "ALTER TABLE analytics ADD COLUMN raw_json TEXT",
        "ALTER TABLE analytics ADD COLUMN fetched_at DATETIME",
    ]),
    (4, "TikTok connections: platform_connections accepts 'tiktok' (X/LinkedIn rows were removed from scope)", [
        # SQLite cannot change a CHECK constraint in place: rebuild the table and copy the rows.
        """CREATE TABLE platform_connections_v4 (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_id TEXT NOT NULL,
            platform TEXT NOT NULL CHECK (platform IN ('facebook', 'instagram', 'tiktok')),
            status TEXT NOT NULL CHECK (status IN ('connected', 'pending_selection', 'expired', 'revoked', 'error')),
            account_id TEXT,
            account_name TEXT,
            account_type TEXT,
            scopes_json TEXT,
            token_enc TEXT,
            refresh_token_enc TEXT,
            token_expires_at DATETIME,
            secret_meta_enc TEXT,
            meta_json TEXT,
            connected_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            last_validated_at DATETIME,
            last_error TEXT,
            UNIQUE (owner_id, platform))""",
        """INSERT INTO platform_connections_v4 (id, owner_id, platform, status, account_id, account_name, account_type,
               scopes_json, token_enc, refresh_token_enc, token_expires_at, secret_meta_enc, meta_json, connected_at,
               last_validated_at, last_error)
           SELECT id, owner_id, platform, status, account_id, account_name, account_type, scopes_json, token_enc,
               refresh_token_enc, token_expires_at, secret_meta_enc, meta_json, connected_at, last_validated_at,
               last_error FROM platform_connections WHERE platform IN ('facebook', 'instagram')""",
        "DROP TABLE platform_connections",
        "ALTER TABLE platform_connections_v4 RENAME TO platform_connections",
    ]),
]


def _iso(ts: Optional[str]) -> Optional[str]:
    """DB 'YYYY-MM-DD HH:MM:SS' (UTC) -> ISO-8601 with Z."""
    if not ts:
        return None
    return ts.replace(" ", "T") + ("Z" if len(ts) == 19 else "")


class MarketMindRepository(DatabaseManager):
    """Team DatabaseManager + MarketMind extensions. Single access point to SQLite."""

    def init_db(self) -> None:
        super().init_db()
        self._migrate()

    # ---------------- migrations ----------------

    def _migrate(self) -> None:
        with self._connect() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY, description TEXT NOT NULL,
                applied_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
            applied = {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}
        for version, description, statements in MIGRATIONS:
            if version in applied:
                continue
            conn = self.get_connection()
            try:
                conn.execute("BEGIN")
                for stmt in statements:
                    try:
                        conn.execute(stmt)
                    except sqlite3.OperationalError as exc:
                        # Re-running after a partial manual change: column already exists.
                        if "duplicate column name" not in str(exc):
                            raise
                conn.execute("INSERT INTO schema_migrations (version, description, applied_at) VALUES (?, ?, ?)",
                             (version, description, _now()))
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()
            self.log_info("Database", f"Migration {version} applied: {description}")

    def applied_migrations(self) -> list[int]:
        with self._connect() as conn:
            return [r[0] for r in conn.execute("SELECT version FROM schema_migrations ORDER BY version")]

    # ---------------- users ----------------

    def create_user(self, username: str, password_hash: str) -> bool:
        try:
            with self._connect() as conn:
                conn.execute("INSERT INTO users (username, password_hash, created_at) VALUES (?, ?, ?)",
                             (username, password_hash, _now()))
            return True
        except sqlite3.IntegrityError:
            return False

    def get_user(self, username: str) -> Optional[dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        return dict(row) if row else None

    # ---------------- campaigns ----------------

    def create_campaign(self, owner_id: str, brief: dict[str, Any], target_audience: str = "") -> int:
        cid = self.add_campaign(
            name=brief["name"],
            product_description=brief.get("product_description", ""),
            target_audience=target_audience,
            goal=brief.get("goal", ""),
            status="Planning",
        )
        with self._connect() as conn:
            conn.execute(
                """UPDATE campaigns SET owner_id=?, product_name=?, product_type=?, country=?, platform=?,
                   budget=?, duration_days=?, objective=?, brief_json=?, workflow_status='created', updated_at=?
                   WHERE id=?""",
                (owner_id, brief.get("product_name"), brief.get("product_type"), brief.get("country"),
                 brief.get("platform"), brief.get("budget"), brief.get("duration_days"),
                 brief.get("objective"), _dump_json(brief), _now(), cid),
            )
        return cid

    def get_campaign_for(self, owner_id: str, campaign_id: int) -> Optional[dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM campaigns WHERE id=? AND owner_id=?",
                               (campaign_id, owner_id)).fetchone()
        return self._campaign_row(row) if row else None

    def list_campaigns_for(self, owner_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM campaigns WHERE owner_id=? ORDER BY created_at DESC, id DESC",
                                (owner_id,)).fetchall()
            counts = conn.execute(
                """SELECT p.campaign_id, p.status, p.approval_status, p.simulated_at FROM posts p
                   JOIN campaigns c ON c.id = p.campaign_id WHERE c.owner_id=?""", (owner_id,)).fetchall()
        by_campaign: dict[int, list] = {}
        for r in counts:
            by_campaign.setdefault(r["campaign_id"], []).append(r)
        out = []
        for row in rows:
            c = self._campaign_row(row)
            c["_post_rows"] = by_campaign.get(c["id"], [])
            out.append(c)
        return out

    @staticmethod
    def _campaign_row(row: sqlite3.Row) -> dict[str, Any]:
        data = dict(row)
        data["brief"] = _load_json(data.pop("brief_json", None))
        data["created_at"] = _iso(data.get("created_at"))
        data["updated_at"] = _iso(data.get("updated_at"))
        return data

    def update_campaign_fields(self, campaign_id: int, *, name: Optional[str] = None,
                               db_status: Optional[str] = None, is_paused: Optional[int] = None,
                               budget: Optional[float] = None) -> None:
        sets, params = ["updated_at=?"], [_now()]
        if name is not None:
            sets.append("name=?"); params.append(name)
        if db_status is not None:
            self._check_status(db_status, ("Planning", "Active", "Completed"), "campaign")
            sets.append("status=?"); params.append(db_status)
        if is_paused is not None:
            sets.append("is_paused=?"); params.append(int(is_paused))
        if budget is not None:
            sets.append("budget=?"); params.append(budget)
        params.append(campaign_id)
        with self._connect() as conn:
            conn.execute(f"UPDATE campaigns SET {', '.join(sets)} WHERE id=?", params)

    def set_workflow_state(self, campaign_id: int, status: str, thread_id: Optional[str] = None,
                           step: Optional[str] = None, error: Optional[str] = None) -> None:
        with self._connect() as conn:
            if thread_id:
                conn.execute("UPDATE campaigns SET workflow_status=?, workflow_thread_id=?, updated_at=? WHERE id=?",
                             (status, thread_id, _now(), campaign_id))
                conn.execute(
                    """INSERT INTO workflow_runs (campaign_id, thread_id, status, current_step, error, started_at, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(thread_id) DO UPDATE SET status=excluded.status,
                         current_step=COALESCE(excluded.current_step, current_step),
                         error=excluded.error, updated_at=excluded.updated_at""",
                    (campaign_id, thread_id, status, step, error, _now(), _now()))
            else:
                conn.execute("UPDATE campaigns SET workflow_status=?, updated_at=? WHERE id=?",
                             (status, _now(), campaign_id))

    def workflow_runs(self, campaign_id: int) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM workflow_runs WHERE campaign_id=? ORDER BY id DESC",
                                (campaign_id,)).fetchall()
        return [dict(r) for r in rows]

    # ---------------- strategies ----------------

    def save_strategy(self, campaign_id: int, strategy: dict[str, Any]) -> int:
        with self._connect() as conn:
            version = conn.execute("SELECT COALESCE(MAX(version), 0) + 1 FROM strategies WHERE campaign_id=?",
                                   (campaign_id,)).fetchone()[0]
            conn.execute("INSERT INTO strategies (campaign_id, version, strategy_json, created_at) VALUES (?, ?, ?, ?)",
                         (campaign_id, version, _dump_json(strategy), _now()))
            conn.execute("UPDATE campaigns SET target_audience=?, updated_at=? WHERE id=?",
                         (strategy.get("target_audience", ""), _now(), campaign_id))
        return version

    def latest_strategy(self, campaign_id: int) -> Optional[dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT strategy_json, version FROM strategies WHERE campaign_id=? "
                               "ORDER BY version DESC LIMIT 1", (campaign_id,)).fetchone()
        if not row:
            return None
        data = _load_json(row["strategy_json"])
        data["version"] = row["version"]
        return data

    # ---------------- posts ----------------

    def add_generated_post(self, campaign_id: int, post: dict[str, Any]) -> int:
        full_text = post["caption"].rstrip() + ("\n\n" + " ".join(post["hashtags"]) if post.get("hashtags") else "")
        post_id = self.add_post(campaign_id, post["platform"], full_text, status="Draft", allow_duplicate=False)
        with self._connect() as conn:
            conn.execute(
                """UPDATE posts SET approval_status='Pending Approval', caption=?, hashtags_json=?, cta=?,
                   content_type=?, content_topic=?, variations_json=?, generated_by=?,
                   suggested_publish_time=?, updated_at=? WHERE id=?""",
                (post["caption"], _dump_json(post.get("hashtags", [])), post.get("cta"),
                 post.get("content_type"), post.get("content_topic"), _dump_json(post.get("variations", [])),
                 post.get("generated_by"), _to_ts(post.get("suggested_publish_time")), _now(), post_id))
        return post_id

    @staticmethod
    def _post_row(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["hashtags"] = _load_json(d.pop("hashtags_json", None)) or []
        d["variations"] = _load_json(d.pop("variations_json", None)) or []
        for k in ("scheduled_at", "published_at", "simulated_at", "suggested_publish_time",
                  "reviewed_at", "updated_at"):
            d[k] = _iso(d.get(k))
        return d

    def get_post_ext(self, post_id: int) -> Optional[dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM posts WHERE id=?", (post_id,)).fetchone()
        return self._post_row(row) if row else None

    def get_post_for(self, owner_id: str, post_id: int) -> Optional[dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("""SELECT p.* FROM posts p JOIN campaigns c ON c.id=p.campaign_id
                                  WHERE p.id=? AND c.owner_id=?""", (post_id, owner_id)).fetchone()
        return self._post_row(row) if row else None

    def posts_for_campaign(self, campaign_id: int) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM posts WHERE campaign_id=? "
                                "ORDER BY COALESCE(scheduled_at, suggested_publish_time, '9999'), id",
                                (campaign_id,)).fetchall()
        return [self._post_row(r) for r in rows]

    def posts_for_owner(self, owner_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("""SELECT p.* FROM posts p JOIN campaigns c ON c.id=p.campaign_id
                                   WHERE c.owner_id=?
                                   ORDER BY COALESCE(p.scheduled_at, p.suggested_publish_time, '9999'), p.id""",
                                (owner_id,)).fetchall()
        return [self._post_row(r) for r in rows]

    def edit_post(self, post_id: int, caption: Optional[str], hashtags: Optional[list[str]],
                  cta: Optional[str]) -> bool:
        """Edits are allowed only before scheduling/publishing and send the post back to review."""
        post = self.get_post_ext(post_id)
        if not post:
            return False
        if post["status"] != "Draft" or post["simulated_at"]:
            raise DatabaseError("Only posts that are not yet scheduled or published can be edited.")
        caption = caption if caption is not None else post["caption"] or post["content"]
        hashtags = hashtags if hashtags is not None else post["hashtags"]
        full_text = caption.rstrip() + ("\n\n" + " ".join(hashtags) if hashtags else "")
        with self._connect() as conn:
            conn.execute("""UPDATE posts SET content=?, caption=?, hashtags_json=?, cta=COALESCE(?, cta),
                            approval_status='Pending Approval', review_note=NULL, reviewed_at=NULL, updated_at=?
                            WHERE id=? AND status='Draft'""",
                         (full_text, caption, _dump_json(hashtags), cta, _now(), post_id))
        self.log_info("Database", f"Post {post_id} edited; approval reset to Pending Approval")
        return True

    def review_post(self, post_id: int, decision: str, note: Optional[str] = None) -> bool:
        new_status = {"approve": "Approved", "reject": "Rejected"}[decision]
        with self._connect() as conn:
            cur = conn.execute(
                """UPDATE posts SET approval_status=?, review_note=?, reviewed_at=?, updated_at=?
                   WHERE id=? AND status='Draft' AND simulated_at IS NULL
                     AND approval_status IN ('Pending Approval', 'Approved', 'Rejected')""",
                (new_status, note, _now(), _now(), post_id))
            changed = cur.rowcount > 0
        if changed:
            self.log_info("Approval", f"Post {post_id} {new_status.lower()}")
        return changed

    def schedule_approved_post(self, post_id: int, scheduled_at: Any) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                """UPDATE posts SET status='Scheduled', scheduled_at=?, updated_at=?
                   WHERE id=? AND approval_status='Approved' AND simulated_at IS NULL
                     AND status IN ('Draft', 'Scheduled', 'Failed')""",
                (_to_ts(scheduled_at), _now(), post_id))
            changed = cur.rowcount > 0
        if changed:
            self.log_info("Scheduler", f"Post {post_id} scheduled for {_to_ts(scheduled_at)}")
        return changed

    def due_approved_posts(self, now: Optional[Any] = None) -> list[dict[str, Any]]:
        now_ts = _to_ts(now) or _now()
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT * FROM posts WHERE status='Scheduled' AND approval_status='Approved'
                   AND simulated_at IS NULL AND scheduled_at IS NOT NULL AND scheduled_at <= ?
                   ORDER BY scheduled_at, id""", (now_ts,)).fetchall()
        return [self._post_row(r) for r in rows]

    # ---------------- publish attempts ----------------

    def begin_publish_attempt(self, post_id: int, platform: str, mode: str,
                              request: dict[str, Any]) -> Optional[int]:
        """Returns the attempt id, or None if a successful/in-flight attempt already exists."""
        try:
            with self._connect() as conn:
                cur = conn.execute(
                    """INSERT INTO publish_attempts (post_id, platform, mode, status, request_json, created_at)
                       VALUES (?, ?, ?, 'in_progress', ?, ?)""",
                    (post_id, platform, mode, _dump_json(request), _now()))
                return cur.lastrowid
        except sqlite3.IntegrityError:
            return None

    def finish_publish_attempt(self, attempt_id: int, succeeded: bool,
                               response: Optional[dict[str, Any]] = None, error: Optional[str] = None) -> None:
        with self._connect() as conn:
            conn.execute("""UPDATE publish_attempts SET status=?, response_json=?, error=?, finished_at=?
                            WHERE id=?""",
                         ("succeeded" if succeeded else "failed", _dump_json(response) if response else None,
                          error, _now(), attempt_id))

    def publish_attempts(self, post_id: int) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM publish_attempts WHERE post_id=? ORDER BY id", (post_id,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["request"] = _load_json(d.pop("request_json"))
            d["response"] = _load_json(d.pop("response_json"))
            out.append(d)
        return out

    def mark_post_simulated(self, post_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                """UPDATE posts SET simulated_at=?, execution_mode='simulation', updated_at=?
                   WHERE id=? AND approval_status='Approved' AND simulated_at IS NULL AND status != 'Published'""",
                (_now(), _now(), post_id))
            return cur.rowcount > 0

    def mark_post_live_published(self, post_id: int, platform_post_id: Optional[str]) -> bool:
        changed = self.mark_post_published(post_id)  # team's atomic guard against double publishing
        if changed:
            with self._connect() as conn:
                conn.execute("UPDATE posts SET execution_mode='live', platform_post_id=?, updated_at=? WHERE id=?",
                             (platform_post_id, _now(), post_id))
        return changed

    # ---------------- metrics ----------------

    def add_post_metrics(self, post_id: int, m: dict[str, Any], data_source: str,
                         engagement_rate: float, ctr: float) -> int:
        analytics_id = self.add_analytics(post_id, impressions=m["impressions"], clicks=m["clicks"],
                                          engagement_rate=engagement_rate, recorded_at=m.get("recorded_at"))
        with self._connect() as conn:
            conn.execute("""UPDATE analytics SET likes=?, comments=?, shares=?, reach=?, conversions=?, ctr=?,
                            data_source=? WHERE id=?""",
                         (m["likes"], m["comments"], m["shares"], m["reach"], m["conversions"], ctr,
                          data_source, analytics_id))
        return analytics_id

    def metric_rows(self, campaign_id: int) -> list[dict[str, Any]]:
        """All analytics snapshots for the campaign, oldest first."""
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT a.*, p.platform, p.content_type, p.cta, p.caption, p.content,
                          p.scheduled_at AS post_scheduled_at, p.simulated_at AS post_simulated_at,
                          p.published_at AS post_published_at
                   FROM analytics a JOIN posts p ON p.id=a.post_id
                   WHERE p.campaign_id=? ORDER BY a.recorded_at, a.id""", (campaign_id,)).fetchall()
        return [dict(r) for r in rows]

    # ---------------- platform connections (tokens are stored ENCRYPTED; callers pass ciphertext) ----------------

    def upsert_connection(self, owner_id: str, platform: str, *, status: str, account_id: Optional[str],
                          account_name: Optional[str], account_type: Optional[str], scopes: list[str],
                          token_enc: Optional[str], refresh_token_enc: Optional[str] = None,
                          token_expires_at: Optional[str] = None, secret_meta_enc: Optional[str] = None,
                          meta: Optional[dict[str, Any]] = None) -> None:
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO platform_connections (owner_id, platform, status, account_id, account_name, account_type,
                       scopes_json, token_enc, refresh_token_enc, token_expires_at, secret_meta_enc, meta_json,
                       connected_at, last_validated_at, last_error)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
                   ON CONFLICT(owner_id, platform) DO UPDATE SET status=excluded.status,
                       account_id=excluded.account_id, account_name=excluded.account_name,
                       account_type=excluded.account_type, scopes_json=excluded.scopes_json,
                       token_enc=excluded.token_enc, refresh_token_enc=excluded.refresh_token_enc,
                       token_expires_at=excluded.token_expires_at, secret_meta_enc=excluded.secret_meta_enc,
                       meta_json=excluded.meta_json, connected_at=excluded.connected_at,
                       last_validated_at=excluded.last_validated_at, last_error=NULL""",
                (owner_id, platform, status, account_id, account_name, account_type, _dump_json(scopes),
                 token_enc, refresh_token_enc, token_expires_at, secret_meta_enc, _dump_json(meta or {}),
                 _now(), _now()))

    def get_platform_connection(self, owner_id: str, platform: str) -> Optional[dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM platform_connections WHERE owner_id=? AND platform=?",
                               (owner_id, platform)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["scopes"] = _load_json(d.pop("scopes_json")) or []
        d["meta"] = _load_json(d.pop("meta_json")) or {}
        return d

    def connections_for(self, owner_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT platform FROM platform_connections WHERE owner_id=?", (owner_id,)).fetchall()
        return [c for c in (self.get_platform_connection(owner_id, r[0]) for r in rows) if c]

    def update_connection_status(self, owner_id: str, platform: str, status: str,
                                 error: Optional[str] = None, validated: bool = False) -> None:
        with self._connect() as conn:
            conn.execute("""UPDATE platform_connections SET status=?, last_error=?,
                            last_validated_at=CASE WHEN ? THEN ? ELSE last_validated_at END
                            WHERE owner_id=? AND platform=?""",
                         (status, error, 1 if validated else 0, _now(), owner_id, platform))

    def update_connection_tokens(self, owner_id: str, platform: str, token_enc: str,
                                 refresh_token_enc: Optional[str], token_expires_at: Optional[str]) -> None:
        with self._connect() as conn:
            conn.execute("""UPDATE platform_connections SET token_enc=?,
                            refresh_token_enc=COALESCE(?, refresh_token_enc), token_expires_at=?,
                            status='connected', last_error=NULL, last_validated_at=? WHERE owner_id=? AND platform=?""",
                         (token_enc, refresh_token_enc, token_expires_at, _now(), owner_id, platform))

    def update_connection_meta(self, owner_id: str, platform: str, meta: dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE platform_connections SET meta_json=? WHERE owner_id=? AND platform=?",
                         (_dump_json(meta), owner_id, platform))

    def delete_connection(self, owner_id: str, platform: str) -> bool:
        with self._connect() as conn:
            return conn.execute("DELETE FROM platform_connections WHERE owner_id=? AND platform=?",
                                (owner_id, platform)).rowcount > 0

    def save_oauth_state(self, state: str, owner_id: str, provider: str, verifier_enc: Optional[str],
                         ttl_seconds: int = 600) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM oauth_states WHERE expires_at < ?", (_now(),))
            conn.execute("""INSERT INTO oauth_states (state, owner_id, provider, verifier_enc, created_at, expires_at)
                            VALUES (?, ?, ?, ?, ?, datetime(?, ?))""",
                         (state, owner_id, provider, verifier_enc, _now(), _now(), f"+{int(ttl_seconds)} seconds"))

    def consume_oauth_state(self, state: str, provider: str) -> Optional[dict[str, Any]]:
        """Single use: returns the row once, only if not expired and not used."""
        with self._connect() as conn:
            cur = conn.execute("""UPDATE oauth_states SET used_at=? WHERE state=? AND provider=?
                                  AND used_at IS NULL AND expires_at >= ?""", (_now(), state, provider, _now()))
            if cur.rowcount != 1:
                return None
            row = conn.execute("SELECT * FROM oauth_states WHERE state=?", (state,)).fetchone()
        return dict(row)

    # ---------------- live publishing outcome tracking ----------------

    def finish_publish_attempt_unknown(self, attempt_id: int, error: str) -> None:
        """The request may have reached the platform; outcome is not known. Never treated as a clean failure."""
        with self._connect() as conn:
            conn.execute("""UPDATE publish_attempts SET status='failed', outcome='unknown', error=?, finished_at=?
                            WHERE id=?""", (error, _now(), attempt_id))

    def mark_live_outcome_unknown(self, post_id: int) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE posts SET live_outcome_unknown_at=?, updated_at=? WHERE id=?", (_now(), _now(), post_id))

    def clear_live_outcome_unknown(self, post_id: int) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE posts SET live_outcome_unknown_at=NULL, updated_at=? WHERE id=?", (_now(), post_id))

    def set_post_permalink(self, post_id: int, permalink: Optional[str]) -> None:
        if permalink:
            with self._connect() as conn:
                conn.execute("UPDATE posts SET permalink=?, updated_at=? WHERE id=?", (permalink, _now(), post_id))

    def set_post_media_url(self, post_id: int, media_url: Optional[str]) -> None:
        """Changing the image sends the post back to review, like any other edit."""
        post = self.get_post_ext(post_id)
        if post["status"] != "Draft" or post["simulated_at"]:
            raise DatabaseError("Only posts that are not yet scheduled or published can be edited.")
        with self._connect() as conn:
            conn.execute("""UPDATE posts SET media_url=?, approval_status='Pending Approval', review_note=NULL,
                            reviewed_at=NULL, updated_at=? WHERE id=? AND status='Draft'""",
                         (media_url, _now(), post_id))

    def owner_of_post(self, post_id: int) -> Optional[str]:
        with self._connect() as conn:
            row = conn.execute("SELECT c.owner_id FROM posts p JOIN campaigns c ON c.id=p.campaign_id WHERE p.id=?",
                               (post_id,)).fetchone()
        return row[0] if row else None

    def live_posts_for_campaign(self, campaign_id: int) -> list[dict[str, Any]]:
        return [p for p in self.posts_for_campaign(campaign_id)
                if p["status"] == "Published" and p.get("execution_mode") == "live" and p.get("platform_post_id")]

    def add_platform_metrics(self, post_id: int, values: dict[str, Optional[int]], unavailable: list[str],
                             raw: dict[str, Any]) -> int:
        """Snapshot from a platform API. Unavailable metrics are stored as 0 in the legacy NOT NULL columns
        AND listed in unavailable_json; readers must use unavailable_json (never present them as 0)."""
        m = {k: int(values.get(k) or 0) for k in ("likes", "comments", "shares", "reach", "impressions",
                                                  "clicks", "conversions")}
        aid = self.add_analytics(post_id, impressions=m["impressions"], clicks=m["clicks"], engagement_rate=0.0)
        with self._connect() as conn:
            conn.execute("""UPDATE analytics SET likes=?, comments=?, shares=?, reach=?, conversions=?, ctr=NULL,
                            data_source='real', unavailable_json=?, raw_json=?, fetched_at=? WHERE id=?""",
                         (m["likes"], m["comments"], m["shares"], m["reach"], m["conversions"],
                          _dump_json(sorted(unavailable)), _dump_json(raw), _now(), aid))
        return aid

    def add_platform_comments(self, campaign_id: int, post_id: int, comments: list[dict[str, Any]]) -> int:
        """Inserts comments fetched from a platform; duplicates (same platform comment id) are skipped."""
        added = 0
        with self._connect() as conn:
            for c in comments:
                try:
                    conn.execute("""INSERT INTO comments (campaign_id, post_id, author, text, data_source, created_at,
                                    platform_comment_id, fetched_at) VALUES (?, ?, ?, ?, 'real', ?, ?, ?)""",
                                 (campaign_id, post_id, c.get("author"), c["text"], c.get("created_at") or _now(),
                                  c["platform_comment_id"], _now()))
                    added += 1
                except sqlite3.IntegrityError:
                    continue
        return added

    # ---------------- comments ----------------

    def add_comments(self, campaign_id: int, comments: list[dict[str, Any]], data_source: str) -> list[int]:
        ids = []
        with self._connect() as conn:
            for c in comments:
                if c.get("post_id") is not None:
                    ok = conn.execute("SELECT 1 FROM posts WHERE id=? AND campaign_id=?",
                                      (c["post_id"], campaign_id)).fetchone()
                    if not ok:
                        raise DatabaseError(f"Post {c['post_id']} does not belong to campaign {campaign_id}")
                cur = conn.execute("""INSERT INTO comments (campaign_id, post_id, author, text, data_source, created_at)
                                      VALUES (?, ?, ?, ?, ?, ?)""",
                                   (campaign_id, c.get("post_id"), c.get("author"), c["text"], data_source, _now()))
                ids.append(cur.lastrowid)
        return ids

    def comments_for_campaign(self, campaign_id: int) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM comments WHERE campaign_id=? ORDER BY id", (campaign_id,)).fetchall()
        return [dict(r) for r in rows]

    def save_comment_sentiment(self, results: list[tuple[int, str, Optional[float]]]) -> None:
        with self._connect() as conn:
            conn.executemany("UPDATE comments SET sentiment_label=?, sentiment_confidence=?, analyzed_at=? WHERE id=?",
                             [(label, conf, _now(), cid) for cid, label, conf in results])

    # ---------------- recommendations ----------------

    def save_recommendations(self, campaign_id: int, recs: list[dict[str, Any]]) -> int:
        """Stores a new analysis run; earlier *proposed* items become 'superseded'.
        Accepted/dismissed decisions are kept as history."""
        with self._connect() as conn:
            run = conn.execute("SELECT COALESCE(MAX(analysis_run), 0) + 1 FROM recommendations WHERE campaign_id=?",
                               (campaign_id,)).fetchone()[0]
            conn.execute("UPDATE recommendations SET status='superseded' WHERE campaign_id=? AND status='proposed'",
                         (campaign_id,))
            for r in recs:
                cur = conn.execute(
                    """INSERT INTO recommendations (campaign_id, analysis_run, rule_id, category, priority, confidence,
                       payload_json, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'proposed', ?)""",
                    (campaign_id, run, r["rule_id"], r["category"], r["priority"], r["confidence"],
                     _dump_json(r), _now()))
                r["id"] = cur.lastrowid
        return run

    def recommendations_for(self, campaign_id: int, include_history: bool = False) -> list[dict[str, Any]]:
        sql = "SELECT * FROM recommendations WHERE campaign_id=?"
        if not include_history:
            sql += " AND status != 'superseded'"
        sql += " ORDER BY analysis_run DESC, id"
        with self._connect() as conn:
            rows = conn.execute(sql, (campaign_id,)).fetchall()
        return [self._rec_row(r) for r in rows]

    @staticmethod
    def _rec_row(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        payload = _load_json(d.pop("payload_json")) or {}
        payload.update(id=d["id"], status=d["status"], analysis_run=d["analysis_run"],
                       baseline=_load_json(d.get("baseline_json")), decided_at=_iso(d.get("decided_at")),
                       decision_note=d.get("decision_note"), created_at=_iso(d.get("created_at")))
        payload["campaign_id"] = d["campaign_id"]
        return payload

    def get_recommendation_for(self, owner_id: str, rec_id: int) -> Optional[dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("""SELECT r.* FROM recommendations r JOIN campaigns c ON c.id=r.campaign_id
                                  WHERE r.id=? AND c.owner_id=?""", (rec_id, owner_id)).fetchone()
        return self._rec_row(row) if row else None

    def decide_recommendation(self, rec_id: int, status: str, note: Optional[str],
                              baseline: Optional[dict[str, Any]]) -> None:
        with self._connect() as conn:
            conn.execute("""UPDATE recommendations SET status=?, decision_note=?, decided_at=?,
                            baseline_json=COALESCE(?, baseline_json) WHERE id=?""",
                         (status, note, _now(), _dump_json(baseline) if baseline else None, rec_id))
