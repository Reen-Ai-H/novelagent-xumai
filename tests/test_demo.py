import json
from pathlib import Path

from pydantic import TypeAdapter

from server import schemas as S
from server.demo import seed_demo


def test_demo_schema_and_references(store):
    seed = json.loads((Path(__file__).parents[1] / "server/demo/hongloumeng.json").read_text(encoding="utf-8"))
    adapter = TypeAdapter(S.Card)
    cards = [adapter.validate_python(c) for c in seed["cards"]]
    overview = S.Overview.model_validate(seed["overview"])
    chapters = [S.ChapterDigest(index=i, **c) for i, c in enumerate(seed["chapters"], 1)]
    chapter_ids = {c.index for c in chapters}
    character_ids = {c.id for c in cards if isinstance(c, S.Character)}
    plotline_ids = {c.id for c in cards if isinstance(c, S.Plotline)}
    assert len({c.id for c in cards}) == len(cards)
    assert all(c.id for c in cards)
    assert {c.kind for c in cards} == set(S.CARD_MODELS)
    for card in cards:
        assert {e.chapter for e in card.evidence} <= chapter_ids
        if isinstance(card, S.Character):
            assert set(card.chapters) <= chapter_ids
            assert {s.chapter for s in card.arc_stages} <= chapter_ids
        if isinstance(card, S.Relationship):
            assert {card.source, card.target} <= character_ids
            assert {c.chapter for c in card.changes} <= chapter_ids
        if isinstance(card, (S.Plotline, S.Event, S.Foreshadowing)):
            assert set(card.characters) <= character_ids
        if isinstance(card, S.Event):
            assert card.chapter in chapter_ids
            assert set(card.plotlines) <= plotline_ids
        if isinstance(card, S.Foreshadowing):
            assert {card.plant.chapter, *(p.chapter for p in card.payoffs)} <= chapter_ids
        if isinstance(card, S.Setting):
            assert set(card.chapters) <= chapter_ids
    for chapter in chapters:
        assert set(chapter.characters) <= character_ids
    for act in overview.acts:
        assert act.start in chapter_ids and act.end in chapter_ids and act.start <= act.end

    seed_demo(store)
    book = store.list_books("local")[0]
    board = store.board("local", book.id)
    assert S.Board.model_validate_json(board.model_dump_json()) == board
    assert book.is_demo and book.status == "ready"
    assert book.word_count == sum(c.words for c in chapters)
    assert book.character_count == len(character_ids)
    assert board.overview == overview and board.chapters == chapters
    persisted = [*board.characters, *board.relationships, *board.plotlines,
                 *board.events, *board.foreshadowings, *board.settings]
    assert {c.id: c for c in persisted} == {c.id: c for c in cards}
    assert all(c["content"] == "" for c in store.chapters_raw(book.id))


def test_demo_seed_is_idempotent(store):
    seed_demo(store)
    original = store.list_books("local")
    seed_demo(store)
    assert store.list_books("local") == original
    assert store.count_books() == 1


def test_demo_does_not_seed_nonempty_shelf(store):
    book = store.create_book("local", "用户作品", [("第一章", "自编测试正文")])
    seed_demo(store)
    assert [b.id for b in store.list_books("local")] == [book]
