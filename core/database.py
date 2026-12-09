from core.crypto import encrypt_token, is_fernet_token, try_decrypt_token
import aiosqlite
import json
import time
from typing import Optional
from core.config import DB_PATH, DEBUG


CREATE_SQL = """
CREATE TABLE IF NOT EXISTS users (
    user_id        INTEGER PRIMARY KEY,
    token          TEXT,
    username       TEXT,
    created_at     REAL,
    last_run_at    REAL,
    total_runs     INTEGER DEFAULT 0,
    avatar         TEXT
);

CREATE TABLE IF NOT EXISTS meta (
    key            TEXT PRIMARY KEY,
    value          TEXT
);

CREATE TABLE IF NOT EXISTS quest_cache (
    user_id        INTEGER PRIMARY KEY,
    data           TEXT NOT NULL,
    fetched_at     REAL NOT NULL
);

-- Every game Discord can detect (from /applications/detectable) - used by the fake-game mode
CREATE TABLE IF NOT EXISTS detectable_games (
    app_id         TEXT PRIMARY KEY,
    name           TEXT NOT NULL,
    aliases        TEXT DEFAULT '',
    icon           TEXT,
    exe            TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_detectable_name ON detectable_games(name COLLATE NOCASE);

-- Completed quests: kept even after Discord removes them from the list
CREATE TABLE IF NOT EXISTS quest_history (
    user_id        INTEGER NOT NULL,
    quest_id       TEXT NOT NULL,
    name           TEXT,
    game           TEXT,
    publisher      TEXT,
    type           TEXT,
    grp            TEXT,
    target         INTEGER DEFAULT 0,
    reward         TEXT,
    completed_ms   INTEGER,
    recorded_at    REAL,
    PRIMARY KEY (user_id, quest_id)
);

-- Quests that expired without being completed and had orbs (so the "missed" total survives Discord removing them)
CREATE TABLE IF NOT EXISTS quest_missed (
    user_id        INTEGER NOT NULL,
    quest_id       TEXT NOT NULL,
    name           TEXT,
    game           TEXT,
    grp            TEXT,
    reward         TEXT,
    orbs           INTEGER DEFAULT 0,
    expires_ms     INTEGER,
    recorded_at    REAL,
    PRIMARY KEY (user_id, quest_id)
);
"""


class Database:
    def __init__(self, path: str = DB_PATH):
        self.path = path
        self._db: Optional[aiosqlite.Connection] = None

    async def connect(self):
        self._db = await aiosqlite.connect(self.path)
        self._db.row_factory = aiosqlite.Row
        await self._db.executescript(CREATE_SQL)
        async with self._db.execute("PRAGMA table_info(users)") as cur:
            cols = {r["name"] for r in await cur.fetchall()}
        if "avatar" not in cols:
            await self._db.execute("ALTER TABLE users ADD COLUMN avatar TEXT")
        async with self._db.execute("PRAGMA table_info(detectable_games)") as cur:
            gcols = {r["name"] for r in await cur.fetchall()}
        if "exe" not in gcols:
            await self._db.execute("ALTER TABLE detectable_games ADD COLUMN exe TEXT DEFAULT ''")
        await self._db.commit()
        print(f"[db] connected to {self.path}")

    async def close(self):
        if self._db:
            await self._db.close()

    async def save_token(self, user_id: int, token: str, username: str = ""):
        cipher = encrypt_token(token)
        now = time.time()
        await self._db.execute(
            """
            INSERT INTO users (user_id, token, username, created_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                token    = excluded.token,
                username = excluded.username
            """,
            (user_id, cipher, username, now),
        )
        await self._db.commit()
        if DEBUG:
            print(f"[db:save] user={user_id} saved (len={len(cipher)})")

    async def get_token(self, user_id: int) -> Optional[str]:
        async with self._db.execute(
            "SELECT user_id, token, username FROM users WHERE user_id = ?",
            (user_id,),
        ) as cur:
            row = await cur.fetchone()

        if not row or not row["token"]:
            if DEBUG:
                print(f"[db:get] user={user_id}: no token")
            return None

        stored = row["token"]

        if not is_fernet_token(stored):
            if DEBUG:
                print(f"[db:get] user={user_id}: plaintext, migrating")
            await self.save_token(
                user_id, stored,
                username=row["username"] if "username" in row.keys() else "",
            )
            return stored

        plain = try_decrypt_token(stored)
        if plain is None:
            if DEBUG:
                print(f"[db:get] user={user_id}: decrypt FAILED")
            return None
        if DEBUG:
            print(f"[db:get] user={user_id}: ok")
        return plain

    async def set_avatar(self, user_id: int, avatar_hash: Optional[str]):
        await self._db.execute(
            "UPDATE users SET avatar = ? WHERE user_id = ?", (avatar_hash or None, user_id))
        await self._db.commit()

    async def delete_user(self, user_id: int):
        """Remove the account and everything stored locally for it."""
        await self._db.execute("DELETE FROM users WHERE user_id = ?", (user_id,))
        await self._db.execute("DELETE FROM quest_cache WHERE user_id = ?", (user_id,))
        await self._db.execute("DELETE FROM quest_history WHERE user_id = ?", (user_id,))
        await self._db.execute("DELETE FROM meta WHERE key IN (?, ?)",
                               (f"last_run:{user_id}", f"avatar_checked:{user_id}"))
        await self._db.commit()

    async def get_all_users(self) -> list:
        async with self._db.execute(
            """
            SELECT user_id, username, avatar, created_at, last_run_at, total_runs,
                CASE WHEN token IS NOT NULL AND token != '' THEN 1 ELSE 0 END AS has_token
            FROM users ORDER BY created_at DESC
            """
        ) as cur:
            return await cur.fetchall()

    async def get_meta(self, key: str, default: str = "") -> str:
        async with self._db.execute(
            "SELECT value FROM meta WHERE key = ?", (key,)
        ) as cur:
            row = await cur.fetchone()
            return row["value"] if row else default

    async def set_meta(self, key: str, value: str):
        await self._db.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        await self._db.commit()

    async def replace_games(self, rows: list):
        await self._db.execute("DELETE FROM detectable_games")
        await self._db.executemany(
            "INSERT OR REPLACE INTO detectable_games (app_id, name, aliases, icon, exe) VALUES (?, ?, ?, ?, ?)", rows)
        await self._db.commit()

    async def get_exes(self, app_ids: list) -> dict:
        out = {}
        for aid in set(app_ids):
            async with self._db.execute("SELECT exe FROM detectable_games WHERE app_id = ?", (aid,)) as cur:
                row = await cur.fetchone()
                out[aid] = [e for e in (row["exe"] or "").split("|") if e] if row else []
        return out

    async def count_games(self, win_only: bool = False) -> int:
        sql = "SELECT COUNT(*) AS n FROM detectable_games" + (" WHERE exe != ''" if win_only else "")
        async with self._db.execute(sql) as cur:
            row = await cur.fetchone()
            return int(row["n"]) if row else 0

    @staticmethod
    def _games_query(q: str, limit: int | None, win_only: bool = False):
        limit = -1 if limit is None else limit
        q = (q or "").strip()
        w = "exe != ''" if win_only else "1"
        if not q:
            return ("SELECT app_id, name FROM detectable_games WHERE " + w + " "
                    "ORDER BY (name GLOB '[A-Za-z0-9]*') DESC, name COLLATE NOCASE LIMIT ?", (limit,))
        esc = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        return ("SELECT app_id, name FROM detectable_games WHERE " + w + " AND "
                "(name LIKE ? ESCAPE '\\' OR aliases LIKE ? ESCAPE '\\') "
                "ORDER BY (name LIKE ? ESCAPE '\\') DESC, length(name), name COLLATE NOCASE LIMIT ?",
                (f"%{esc}%", f"%{esc}%", f"{esc}%", limit))

    async def search_games(self, q: str, limit: int | None = None, win_only: bool = False) -> list:
        sql, args = self._games_query(q, limit, win_only)
        async with self._db.execute(sql, args) as cur:
            return [(r["app_id"], r["name"]) for r in await cur.fetchall()]

    def search_games_sync(self, q: str, limit: int | None = None, win_only: bool = False) -> list:
        import sqlite3
        sql, args = self._games_query(q, limit, win_only)
        con = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True, timeout=5)
        try:
            return con.execute(sql, args).fetchall()
        finally:
            con.close()

    async def get_quest_cache(self, user_id: int):
        async with self._db.execute(
            "SELECT data, fetched_at FROM quest_cache WHERE user_id = ?", (user_id,)
        ) as cur:
            row = await cur.fetchone()
        if not row:
            return None
        try:
            data = json.loads(row["data"])
        except Exception:
            return None
        if not isinstance(data, list):
            return None
        return data, float(row["fetched_at"])

    async def set_quest_cache(self, user_id: int, quests: list, fetched_at: float):
        await self._db.execute(
            "INSERT INTO quest_cache (user_id, data, fetched_at) VALUES (?, ?, ?) "
            "ON CONFLICT(user_id) DO UPDATE SET data = excluded.data, "
            "fetched_at = excluded.fetched_at",
            (user_id, json.dumps(quests, ensure_ascii=False), fetched_at),
        )
        await self._db.commit()

    async def get_last_run(self, user_id: int):
        raw = await self.get_meta(f"last_run:{user_id}", "")
        if not raw:
            return None
        try:
            d = json.loads(raw)
        except Exception:
            return None
        return d if isinstance(d, dict) else None

    async def set_last_run(self, user_id: int, data: dict):
        await self.set_meta(f"last_run:{user_id}", json.dumps(data, ensure_ascii=False))

    async def clear_quest_cache(self, user_id: int | None = None):
        if user_id is None:
            await self._db.execute("DELETE FROM quest_cache")
        else:
            await self._db.execute("DELETE FROM quest_cache WHERE user_id = ?", (user_id,))
        await self._db.commit()

    async def archive_completed(self, user_id: int, quests: list) -> int:
        rows = []
        now = time.time()
        for q in quests or []:
            if q.get("state") != "completed" or not q.get("id"):
                continue
            rows.append((
                user_id, str(q["id"]), q.get("name") or "", q.get("game") or "",
                q.get("publisher") or "", q.get("type") or "", q.get("group") or "",
                int(q.get("target") or 0), q.get("reward") or "",
                int(q.get("completed_ms") or now * 1000), now,
            ))
        if not rows:
            return 0
        async with self._db.execute(
                "SELECT COUNT(*) AS n FROM quest_history WHERE user_id = ?", (user_id,)) as cur:
            before = (await cur.fetchone())["n"]
        await self._db.executemany(
            "INSERT INTO quest_history (user_id, quest_id, name, game, publisher, type, grp, "
            "target, reward, completed_ms, recorded_at) VALUES (?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(user_id, quest_id) DO UPDATE SET name = excluded.name, "
            "game = excluded.game, publisher = excluded.publisher, type = excluded.type, "
            "grp = excluded.grp, target = excluded.target, reward = excluded.reward, "
            "completed_ms = COALESCE(quest_history.completed_ms, excluded.completed_ms)",
            rows,
        )
        await self._db.commit()
        async with self._db.execute(
                "SELECT COUNT(*) AS n FROM quest_history WHERE user_id = ?", (user_id,)) as cur:
            after = (await cur.fetchone())["n"]
        return max(0, after - before)

    async def get_history(self, user_id: int) -> list:
        async with self._db.execute(
                "SELECT quest_id, name, game, publisher, type, grp, target, reward, "
                "completed_ms, recorded_at FROM quest_history WHERE user_id = ? "
                "ORDER BY completed_ms DESC, recorded_at DESC", (user_id,)) as cur:
            rows = await cur.fetchall()
        return [{
            "id": r["quest_id"], "name": r["name"] or "", "game": r["game"] or "",
            "publisher": r["publisher"] or "", "type": r["type"] or "",
            "group": r["grp"] or "", "target": r["target"] or 0, "reward": r["reward"] or "",
            "completed_ms": r["completed_ms"], "recorded_at": r["recorded_at"],
        } for r in rows]

    async def clear_history(self, user_id: int):
        await self._db.execute("DELETE FROM quest_history WHERE user_id = ?", (user_id,))
        await self._db.commit()

    async def archive_missed(self, user_id: int, quests: list) -> int:
        from core.orbs import quest_orbs
        now = time.time()
        rows = []
        for q in quests or []:
            if q.get("state") != "expired" or not q.get("id"):
                continue
            o = quest_orbs(q)
            if o <= 0:
                continue
            rows.append((user_id, str(q["id"]), q.get("name") or "", q.get("game") or "",
                         q.get("group") or "", q.get("reward") or "", o,
                         int(q.get("expires_ms") or 0), now))
        if not rows:
            return 0
        await self._db.executemany(
            "INSERT INTO quest_missed (user_id, quest_id, name, game, grp, reward, orbs, "
            "expires_ms, recorded_at) VALUES (?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(user_id, quest_id) DO UPDATE SET name = excluded.name, "
            "game = excluded.game, grp = excluded.grp, reward = excluded.reward, "
            "orbs = excluded.orbs, expires_ms = excluded.expires_ms", rows)
        await self._db.commit()
        return len(rows)

    async def get_missed(self, user_id: int) -> list:
        async with self._db.execute(
                "SELECT quest_id, name, game, grp, reward, orbs, expires_ms FROM quest_missed "
                "WHERE user_id = ? ORDER BY expires_ms DESC", (user_id,)) as cur:
            rows = await cur.fetchall()
        return [{"id": r["quest_id"], "name": r["name"] or "", "game": r["game"] or "",
                 "group": r["grp"] or "", "reward": r["reward"] or "", "orbs": r["orbs"] or 0,
                 "expires_ms": r["expires_ms"]} for r in rows]
