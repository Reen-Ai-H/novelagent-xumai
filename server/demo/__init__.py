"""示例作品：首次启动且书架为空时写入，让新用户不上传也能看到完整的拆解效果。

示例只有拆解结果、不附带正文（章节 content 为空），因此不能重新拆解，但可以编辑和删除。
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import TypeAdapter

from .. import schemas as S
from ..store import Store, new_id

_SEED = Path(__file__).with_name("hongloumeng.json")
_CARD = TypeAdapter(S.Card)


def seed_demo(store: Store, owner_id: str = "local") -> None:
    if store.count_books(owner_id) > 0:
        return
    seed = json.loads(_SEED.read_text(encoding="utf-8"))
    chapters = seed["chapters"]
    book_id = store.create_book(
        owner_id, seed["book"]["title"], [(c["title"], "") for c in chapters],
        author=seed["book"]["author"], source_kind="reference", is_demo=True,
        book_id=seed["book"]["id"] if owner_id == "local" else None,
    )
    digests = [S.ChapterDigest(index=i + 1, **c) for i, c in enumerate(chapters)]
    cards = [_CARD.validate_python(c) for c in seed["cards"]]
    if owner_id != "local":
        ids = {c.id: new_id("c") for c in cards}
        for card in cards:
            card.id = ids[card.id]
            if isinstance(card, S.Relationship):
                card.source, card.target = ids[card.source], ids[card.target]
            if isinstance(card, (S.Plotline, S.Event, S.Foreshadowing)):
                card.characters = [ids[c] for c in card.characters]
            if isinstance(card, S.Event):
                card.plotlines = [ids[p] for p in card.plotlines]
        for digest in digests:
            digest.characters = [ids[c] for c in digest.characters]
            digest.pov = ids.get(digest.pov, digest.pov)
    store.publish_analysis(book_id, S.Overview.model_validate(seed["overview"]), digests, cards)
    store.set_word_counts(book_id, [c["words"] for c in chapters])
