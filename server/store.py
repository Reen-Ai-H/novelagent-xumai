"""SQLite 存储层：一本书 = books 一行 + chapters 多行 + cards 多行 + jobs 多行。

每次调用开一个短连接（WAL），避免跨线程共享连接；所有写入都在事务里。
路由和管线只通过这里读写，不直接写 SQL。
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from . import schemas as S

SCHEMA = """
CREATE TABLE IF NOT EXISTS books(
  id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, title TEXT NOT NULL, author TEXT DEFAULT '',
  source_kind TEXT DEFAULT 'reference', status TEXT DEFAULT 'draft', is_demo INTEGER DEFAULT 0,
  word_count INTEGER DEFAULT 0, chapter_count INTEGER DEFAULT 0,
  overview TEXT DEFAULT '{}', created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS chapters(
  book_id TEXT NOT NULL, idx INTEGER NOT NULL, title TEXT, content TEXT DEFAULT '',
  word_count INTEGER DEFAULT 0, digest TEXT DEFAULT '{}', extraction TEXT,
  PRIMARY KEY(book_id, idx));
CREATE TABLE IF NOT EXISTS cards(
  id TEXT PRIMARY KEY, book_id TEXT NOT NULL, kind TEXT NOT NULL, sort INTEGER DEFAULT 0,
  data TEXT NOT NULL, origin TEXT DEFAULT 'ai', user_edited INTEGER DEFAULT 0, updated_at TEXT);
CREATE INDEX IF NOT EXISTS cards_book ON cards(book_id, kind, sort);
CREATE TABLE IF NOT EXISTS jobs(
  id TEXT PRIMARY KEY, book_id TEXT NOT NULL, status TEXT NOT NULL, stage TEXT DEFAULT 'queued',
  done INTEGER DEFAULT 0, total INTEGER DEFAULT 0, message TEXT DEFAULT '', error TEXT DEFAULT '',
  prompt_tokens INTEGER DEFAULT 0, completion_tokens INTEGER DEFAULT 0,
  provider TEXT DEFAULT '', model TEXT DEFAULT '', created_at TEXT, finished_at TEXT);
CREATE INDEX IF NOT EXISTS jobs_book ON jobs(book_id, created_at);
CREATE TABLE IF NOT EXISTS users(
  id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(
  token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  expires_at INTEGER NOT NULL, created_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS sessions_expiry ON sessions(expires_at);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class NotFound(LookupError):
    pass


class ChapterConflict(ValueError):
    pass


class ChapterEditError(ValueError):
    pass


class Store:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    # ---------- books ----------

    def create_book(
        self,
        owner_id: str,
        title: str,
        chapters: list[tuple[str, str]],
        *,
        author: str = "",
        source_kind: str = "reference",
        is_demo: bool = False,
        book_id: str | None = None,
    ) -> str:
        book_id = book_id or new_id("b")
        ts = now()
        words = [len("".join(text.split())) for _, text in chapters]
        with self._db() as db:
            db.execute(
                "INSERT INTO books(id,owner_id,title,author,source_kind,is_demo,word_count,"
                "chapter_count,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (book_id, owner_id, title, author, source_kind, int(is_demo), sum(words),
                 len(chapters), ts, ts),
            )
            db.executemany(
                "INSERT INTO chapters(book_id,idx,title,content,word_count) VALUES(?,?,?,?,?)",
                [(book_id, i + 1, t, c, words[i]) for i, (t, c) in enumerate(chapters)],
            )
        return book_id

    def _book(self, db: sqlite3.Connection, row: sqlite3.Row) -> S.Book:
        job_row = db.execute(
            "SELECT * FROM jobs WHERE book_id=? ORDER BY created_at DESC, rowid DESC LIMIT 1",
            (row["id"],),
        ).fetchone()
        count = db.execute(
            "SELECT COUNT(*) FROM cards WHERE book_id=? AND kind='character'", (row["id"],)
        ).fetchone()[0]
        overview = json.loads(row["overview"] or "{}")
        return S.Book(
            **{k: row[k] for k in ("id", "title", "author", "source_kind", "status", "word_count",
                                   "chapter_count", "created_at", "updated_at")},
            is_demo=bool(row["is_demo"]),
            character_count=count,
            logline=overview.get("logline", ""),
            job=S.Job(**dict(job_row)) if job_row else None,
        )

    def _book_row(self, db: sqlite3.Connection, owner_id: str, book_id: str) -> sqlite3.Row:
        row = db.execute(
            "SELECT * FROM books WHERE id=? AND owner_id=?", (book_id, owner_id)
        ).fetchone()
        if row is None:
            raise NotFound(book_id)
        return row

    def list_books(self, owner_id: str) -> list[S.Book]:
        with self._db() as db:
            rows = db.execute(
                "SELECT * FROM books WHERE owner_id=? ORDER BY updated_at DESC", (owner_id,)
            ).fetchall()
            return [self._book(db, r) for r in rows]

    def get_book(self, owner_id: str, book_id: str) -> S.Book:
        with self._db() as db:
            return self._book(db, self._book_row(db, owner_id, book_id))

    def book_title(self, book_id: str) -> str:
        with self._db() as db:
            row = db.execute("SELECT title FROM books WHERE id=?", (book_id,)).fetchone()
        return row["title"] if row else ""

    def set_word_counts(self, book_id: str, words: list[int]) -> None:
        """仅供示例书使用：示例不附带正文，字数来自种子数据。"""

        with self._db() as db:
            db.executemany("UPDATE chapters SET word_count=? WHERE book_id=? AND idx=?",
                           [(w, book_id, i + 1) for i, w in enumerate(words)])
            db.execute("UPDATE books SET word_count=? WHERE id=?", (sum(words), book_id))

    def count_books(self, owner_id: str | None = None) -> int:
        with self._db() as db:
            if owner_id is not None:
                return db.execute("SELECT COUNT(*) FROM books WHERE owner_id=?", (owner_id,)).fetchone()[0]
            return db.execute("SELECT COUNT(*) FROM books").fetchone()[0]

    # ---------- accounts (never return credential rows through the API) ----------

    def create_user(self, email: str, password_hash: str) -> S.User:
        user = S.User(id=new_id("u"), email=email, created_at=now())
        with self._db() as db:
            db.execute("INSERT INTO users VALUES(?,?,?,?)",
                       (user.id, email, password_hash, user.created_at))
        return user

    def user_credentials(self, email: str) -> dict[str, Any] | None:
        with self._db() as db:
            row = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
            return dict(row) if row else None

    def create_session(self, token_hash: str, user_id: str, timestamp: int, ttl: int) -> None:
        with self._db() as db:
            db.execute("DELETE FROM sessions WHERE expires_at<=?", (timestamp,))
            db.execute("INSERT INTO sessions VALUES(?,?,?,?)",
                       (token_hash, user_id, timestamp + ttl, timestamp))

    def resolve_session(self, token_hash: str, timestamp: int, ttl: int) -> S.User | None:
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT users.id,users.email,users.created_at FROM sessions JOIN users "
                "ON users.id=sessions.user_id WHERE token_hash=? AND expires_at>?",
                (token_hash, timestamp),
            ).fetchone()
            if row is None:
                db.execute("DELETE FROM sessions WHERE token_hash=?", (token_hash,))
                return None
            db.execute("UPDATE sessions SET expires_at=? WHERE token_hash=?", (timestamp + ttl, token_hash))
            return S.User(**dict(row))

    def delete_session(self, token_hash: str) -> None:
        with self._db() as db:
            db.execute("DELETE FROM sessions WHERE token_hash=?", (token_hash,))

    def patch_book(self, owner_id: str, book_id: str, patch: S.BookPatch) -> S.Book:
        fields = patch.model_dump(exclude_none=True)
        if "overview" in fields:
            fields["overview"] = json.dumps(fields["overview"], ensure_ascii=False)
        with self._db() as db:
            self._book_row(db, owner_id, book_id)
            if fields:
                sets = ",".join(f"{k}=?" for k in fields) + ",updated_at=?"
                db.execute(f"UPDATE books SET {sets} WHERE id=?", (*fields.values(), now(), book_id))
        return self.get_book(owner_id, book_id)

    def set_book_status(self, book_id: str, status: str) -> None:
        with self._db() as db:
            db.execute("UPDATE books SET status=?,updated_at=? WHERE id=?", (status, now(), book_id))

    def delete_book(self, owner_id: str, book_id: str) -> None:
        with self._db() as db:
            self._book_row(db, owner_id, book_id)
            for table in ("cards", "chapters", "jobs"):
                db.execute(f"DELETE FROM {table} WHERE book_id=?", (book_id,))
            db.execute("DELETE FROM books WHERE id=?", (book_id,))

    # ---------- chapters ----------

    def patch_chapter(self, owner_id: str, book_id: str, index: int, title: str) -> S.Book:
        return self._edit_chapters(owner_id, book_id, index, "title", title=title)

    def merge_chapter(self, owner_id: str, book_id: str, index: int) -> S.Book:
        return self._edit_chapters(owner_id, book_id, index, "merge")

    def split_chapter(self, owner_id: str, book_id: str, index: int,
                      offset: int, title: str | None = None) -> S.Book:
        return self._edit_chapters(owner_id, book_id, index, "split", offset=offset, title=title)

    def delete_chapter(self, owner_id: str, book_id: str, index: int) -> S.Book:
        return self._edit_chapters(owner_id, book_id, index, "delete")

    def _edit_chapters(self, owner_id: str, book_id: str, index: int, action: str,
                       *, offset: int = 0, title: str | None = None) -> S.Book:
        """持写锁复核归属和状态，章节与统计一起提交；绝不改动用户卡片。

        取消过的 draft 也可能有抽取缓存；编辑后清空章节缓存以免复用旧序号或正文。
        """
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            book = self._book_row(db, owner_id, book_id)
            if book["status"] != "draft":
                raise ChapterConflict("只能在开始拆解前修正分章。")
            rows = db.execute("SELECT idx,title,content FROM chapters WHERE book_id=? ORDER BY idx",
                              (book_id,)).fetchall()
            position = next((i for i, row in enumerate(rows) if row["idx"] == index), None)
            if position is None:
                raise NotFound(f"{book_id}#{index}")
            chapters = [(row["title"], row["content"]) for row in rows]
            old_title, content = chapters[position]
            if action == "title":
                chapters[position] = (S.ChapterPatch(title=title).title, content)
            elif action == "merge":
                if position + 1 == len(chapters):
                    raise ChapterEditError("最后一章没有可合并的下一章。")
                chapters[position:position + 2] = [(old_title, content + "\n\n" + chapters[position + 1][1])]
            elif action == "split":
                request = S.ChapterSplit(offset=offset, title=title)
                if request.offset >= len(content):
                    raise ChapterEditError("拆分位置须在正文内部。")
                left, right = content[:request.offset], content[request.offset:]
                if not left.strip() or not right.strip():
                    raise ChapterEditError("拆分后的两章都须包含正文。")
                chapters[position:position + 1] = [
                    (old_title, left), (request.title or f"{old_title}（续）", right),
                ]
            elif action == "delete":
                del chapters[position]
            else:
                raise ValueError("未知章节操作。")
            words = [len("".join(body.split())) for _, body in chapters]
            db.execute("DELETE FROM chapters WHERE book_id=?", (book_id,))
            db.executemany(
                "INSERT INTO chapters(book_id,idx,title,content,word_count) VALUES(?,?,?,?,?)",
                [(book_id, i, heading, body, words[i - 1])
                 for i, (heading, body) in enumerate(chapters, 1)],
            )
            db.execute("UPDATE books SET chapter_count=?,word_count=?,updated_at=? WHERE id=?",
                       (len(chapters), sum(words), now(), book_id))
            return self._book(db, self._book_row(db, owner_id, book_id))

    def chapter_text(self, owner_id: str, book_id: str, index: int) -> S.ChapterText:
        with self._db() as db:
            self._book_row(db, owner_id, book_id)
            row = db.execute(
                "SELECT * FROM chapters WHERE book_id=? AND idx=?", (book_id, index)
            ).fetchone()
        if row is None:
            raise NotFound(f"{book_id}#{index}")
        return S.ChapterText(index=row["idx"], title=row["title"], content=row["content"],
                             words=row["word_count"])

    def chapters_raw(self, book_id: str) -> list[dict[str, Any]]:
        """管线专用：含正文与已缓存的单章抽取结果。"""

        with self._db() as db:
            rows = db.execute(
                "SELECT * FROM chapters WHERE book_id=? ORDER BY idx", (book_id,)
            ).fetchall()
        return [
            {**dict(r), "extraction": json.loads(r["extraction"]) if r["extraction"] else None}
            for r in rows
        ]

    def save_extraction(self, book_id: str, index: int, extraction: dict[str, Any]) -> None:
        with self._db() as db:
            db.execute(
                "UPDATE chapters SET extraction=? WHERE book_id=? AND idx=?",
                (json.dumps(extraction, ensure_ascii=False), book_id, index),
            )

    def clear_extractions(self, book_id: str) -> None:
        with self._db() as db:
            db.execute("UPDATE chapters SET extraction=NULL WHERE book_id=?", (book_id,))

    # ---------- cards ----------

    @staticmethod
    def _card(row: sqlite3.Row) -> S.CardBase:
        data = json.loads(row["data"])
        data.update(id=row["id"], origin=row["origin"], user_edited=bool(row["user_edited"]),
                    kind=row["kind"])
        return S.CARD_MODELS[row["kind"]].model_validate(data)

    def board(self, owner_id: str, book_id: str) -> S.Board:
        with self._db() as db:
            # One snapshot: edits cannot interleave the book, chapter and card reads.
            db.execute("BEGIN")
            book_row = self._book_row(db, owner_id, book_id)
            book = self._book(db, book_row)
            chapters = db.execute(
                "SELECT idx,title,word_count,digest FROM chapters WHERE book_id=? ORDER BY idx",
                (book_id,),
            ).fetchall()
            cards = db.execute(
                "SELECT * FROM cards WHERE book_id=? ORDER BY kind, sort, rowid", (book_id,)
            ).fetchall()
        grouped: dict[str, list[S.CardBase]] = {k: [] for k in S.CARD_MODELS}
        for row in cards:
            grouped[row["kind"]].append(self._card(row))
        digests = []
        for c in chapters:
            digest = json.loads(c["digest"] or "{}")
            digest.update(index=c["idx"], title=c["title"], words=c["word_count"])
            digests.append(S.ChapterDigest.model_validate(digest))
        return S.Board(
            book=book,
            overview=S.Overview.model_validate(json.loads(book_row["overview"] or "{}")),
            chapters=digests,
            characters=grouped["character"],
            relationships=grouped["relationship"],
            plotlines=grouped["plotline"],
            events=grouped["event"],
            foreshadowings=grouped["foreshadowing"],
            settings=grouped["setting"],
        )

    def import_board(self, owner_id: str, board: S.Board) -> str:
        """保存已校验并重映射 id 的备份；不接续任务、不写正文，完整保留卡片来源。"""
        book_id, ts = new_id("b"), now()
        book = board.book
        with self._db() as db:
            db.execute(
                "INSERT INTO books(id,owner_id,title,author,source_kind,status,is_demo,word_count,"
                "chapter_count,overview,created_at,updated_at) VALUES(?,?,?,?,?,'ready',0,?,?,?,?,?)",
                (book_id, owner_id, book.title, book.author, book.source_kind,
                 sum(c.words for c in board.chapters), len(board.chapters),
                 board.overview.model_dump_json(), ts, ts),
            )
            db.executemany(
                "INSERT INTO chapters(book_id,idx,title,word_count,digest) VALUES(?,?,?,?,?)",
                [(book_id, c.index, c.title, c.words,
                  c.model_dump_json(exclude={"index", "title", "words"})) for c in board.chapters],
            )
            cards = [*board.characters, *board.relationships, *board.plotlines,
                     *board.events, *board.foreshadowings, *board.settings]
            db.executemany(
                "INSERT INTO cards(id,book_id,kind,sort,data,origin,user_edited,updated_at) VALUES(?,?,?,?,?,?,?,?)",
                [(c.id, book_id, c.kind, i, self._dump(c), c.origin, int(c.user_edited), ts)
                 for i, c in enumerate(cards)],
            )
        return book_id

    def has_text(self, owner_id: str, book_id: str) -> bool:
        with self._db() as db:
            self._book_row(db, owner_id, book_id)
            rows = db.execute("SELECT content FROM chapters WHERE book_id=?", (book_id,))
            return any(row["content"].strip() for row in rows)

    def create_card(self, owner_id: str, book_id: str, card: S.CardBase) -> S.CardBase:
        card_id = card.id or new_id("c")
        kind = card.kind  # type: ignore[attr-defined]
        with self._db() as db:
            self._book_row(db, owner_id, book_id)
            sort = db.execute(
                "SELECT COALESCE(MAX(sort),0)+1 FROM cards WHERE book_id=? AND kind=?",
                (book_id, kind),
            ).fetchone()[0]
            db.execute(
                "INSERT INTO cards(id,book_id,kind,sort,data,origin,user_edited,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (card_id, book_id, kind, sort, self._dump(card), card.origin,
                 int(card.user_edited), now()),
            )
            row = db.execute("SELECT * FROM cards WHERE id=?", (card_id,)).fetchone()
        return self._card(row)

    def patch_card(self, owner_id: str, book_id: str, card_id: str, patch: dict[str, Any]) -> S.CardBase:
        """合并字段后按该卡片类型整体校验；任何用户修改都会打上 user_edited。"""

        with self._db() as db:
            self._book_row(db, owner_id, book_id)
            row = db.execute(
                "SELECT * FROM cards WHERE id=? AND book_id=?", (card_id, book_id)
            ).fetchone()
            if row is None:
                raise NotFound(card_id)
            data = json.loads(row["data"])
            data.update({k: v for k, v in patch.items()
                         if k not in ("id", "kind", "origin", "user_edited")})
            data["kind"] = row["kind"]
            card = S.CARD_MODELS[row["kind"]].model_validate(data)
            db.execute(
                "UPDATE cards SET data=?,user_edited=1,updated_at=? WHERE id=?",
                (self._dump(card), now(), card_id),
            )
            db.execute("UPDATE books SET updated_at=? WHERE id=?", (now(), book_id))
            row = db.execute("SELECT * FROM cards WHERE id=?", (card_id,)).fetchone()
        return self._card(row)

    def delete_card(self, owner_id: str, book_id: str, card_id: str) -> None:
        with self._db() as db:
            self._book_row(db, owner_id, book_id)
            cur = db.execute("DELETE FROM cards WHERE id=? AND book_id=?", (card_id, book_id))
            if cur.rowcount == 0:
                raise NotFound(card_id)

    @staticmethod
    def _dump(card: S.CardBase) -> str:
        return json.dumps(
            card.model_dump(exclude={"id", "origin", "user_edited", "kind"}), ensure_ascii=False
        )

    def publish_analysis(
        self,
        book_id: str,
        overview: S.Overview,
        digests: list[S.ChapterDigest],
        cards: list[S.CardBase],
    ) -> None:
        """一次事务发布整本分析结果：替换未被用户改过的 AI 卡片，保留用户改过和手建的。"""

        ts = now()
        with self._db() as db:
            db.execute(
                "DELETE FROM cards WHERE book_id=? AND origin='ai' AND user_edited=0", (book_id,)
            )
            for sort, card in enumerate(cards):
                db.execute(
                    "INSERT OR IGNORE INTO cards(id,book_id,kind,sort,data,origin,user_edited,"
                    "updated_at) VALUES(?,?,?,?,?,'ai',0,?)",
                    (card.id or new_id("c"), book_id, card.kind, sort,  # type: ignore[attr-defined]
                     self._dump(card), ts),
                )
            for d in digests:
                db.execute(
                    "UPDATE chapters SET digest=? WHERE book_id=? AND idx=?",
                    (json.dumps(d.model_dump(exclude={"index", "title", "words"}),
                                ensure_ascii=False), book_id, d.index),
                )
            db.execute(
                "UPDATE books SET overview=?,status='ready',updated_at=? WHERE id=?",
                (json.dumps(overview.model_dump(), ensure_ascii=False), ts, book_id),
            )

    def kept_cards(self, book_id: str) -> list[S.CardBase]:
        """重新分析时不会被覆盖的卡片（用户改过或手建），供管线去重和复用 id。"""

        with self._db() as db:
            rows = db.execute(
                "SELECT * FROM cards WHERE book_id=? AND (origin='user' OR user_edited=1)",
                (book_id,),
            ).fetchall()
        return [self._card(r) for r in rows]

    def character_ids(self, book_id: str) -> dict[str, str]:
        """管线重新拆解时复用人物 id，保留手动卡片中的人物引用。"""

        with self._db() as db:
            rows = db.execute(
                "SELECT * FROM cards WHERE book_id=? AND kind='character'", (book_id,)
            ).fetchall()
        return {self._card(row).name: row["id"] for row in rows}

    # ---------- jobs ----------

    def enqueue_job(self, owner_id: str, book_id: str) -> S.Job:
        job_id = new_id("j")
        with self._db() as db:
            self._book_row(db, owner_id, book_id)
            active = db.execute(
                "SELECT * FROM jobs WHERE book_id=? AND status IN ('queued','running')", (book_id,)
            ).fetchone()
            if active:
                return S.Job(**dict(active))
            db.execute(
                "INSERT INTO jobs(id,book_id,status,created_at) VALUES(?,?,'queued',?)",
                (job_id, book_id, now()),
            )
            db.execute("UPDATE books SET status='queued',updated_at=? WHERE id=?", (now(), book_id))
            row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        return S.Job(**dict(row))

    def claim_job(self) -> tuple[str, str] | None:
        """取一个待处理任务。running 状态的任务视为上次进程中断，直接续跑（单章结果有缓存）。"""

        with self._db() as db:
            row = db.execute(
                "SELECT id,book_id FROM jobs WHERE status IN ('running','queued') "
                "ORDER BY status DESC, created_at LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            db.execute("UPDATE jobs SET status='running' WHERE id=?", (row["id"],))
            db.execute("UPDATE books SET status='analyzing' WHERE id=?", (row["book_id"],))
        return row["id"], row["book_id"]

    def update_job(self, job_id: str, **fields: Any) -> None:
        if not fields:
            return
        tokens = {k: fields.pop(k) for k in ("add_prompt_tokens", "add_completion_tokens")
                  if k in fields}
        sets = [f"{k}=?" for k in fields]
        values = list(fields.values())
        for key, value in tokens.items():
            col = key.removeprefix("add_")
            sets.append(f"{col}={col}+?")
            values.append(value)
        with self._db() as db:
            db.execute(f"UPDATE jobs SET {','.join(sets)} WHERE id=?", (*values, job_id))

    def job_status(self, job_id: str) -> str:
        with self._db() as db:
            row = db.execute("SELECT status FROM jobs WHERE id=?", (job_id,)).fetchone()
        return row["status"] if row else "cancelled"

    def cancel_job(self, owner_id: str, book_id: str) -> None:
        with self._db() as db:
            self._book_row(db, owner_id, book_id)
            cur = db.execute(
                "UPDATE jobs SET status='cancelled',finished_at=? WHERE book_id=? "
                "AND status IN ('queued','running')", (now(), book_id),
            )
            if cur.rowcount:
                has_result = db.execute(
                    "SELECT COUNT(*) FROM cards WHERE book_id=?", (book_id,)
                ).fetchone()[0]
                db.execute("UPDATE books SET status=? WHERE id=?",
                           ("ready" if has_result else "draft", book_id))
