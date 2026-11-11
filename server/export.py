"""无正文的拆书备份与可直接阅读的 Markdown 笔记。"""

from __future__ import annotations

import html
import re
from datetime import datetime, timezone
from urllib.parse import quote

from . import schemas as S
from .store import new_id

GROUPS = ("characters", "relationships", "plotlines", "events", "foreshadowings", "settings")
BEATS = dict(setup="铺垫", inciting="触发", development="发展", turn="转折", climax="高潮", resolution="收束")
STATUS = dict(open="未回收", partial="部分回收", resolved="已回收", ongoing="进行中")
CATEGORIES = dict(location="地点", faction="组织", item="物品", rule="规则", concept="概念")
RELATIONS = dict(family="亲属", romance="情感", friend="朋友", ally="同盟", mentor="师徒",
                 servant="主仆", rival="对手", enemy="敌对", other="其他")


def envelope(board: S.Board) -> S.BoardExport:
    return S.BoardExport(format="xumai-board", version=1, exported_at=datetime.now(timezone.utc), board=board)


def attachment(title: str, extension: str) -> str:
    safe = re.sub(r'[\x00-\x1f\x7f<>:"/\\|?*]', "", title).strip(" .")[:120] or "作品"
    return f"attachment; filename=\"xumai-board.{extension}\"; filename*=UTF-8''{quote(safe + '-拆解.' + extension, safe='')}"


def restore(raw: bytes) -> S.Board:
    board = S.BoardExport.model_validate_json(raw).board
    cards = [card for group in GROUPS for card in getattr(board, group)]
    ids = [card.id for card in cards]
    if any(not i for i in ids) or len(set(ids)) != len(ids):
        raise ValueError("卡片编号重复或缺失。")
    chapters = {c.index for c in board.chapters}
    if [c.index for c in board.chapters] != list(range(1, len(board.chapters) + 1)):
        raise ValueError("章节编号必须连续。")
    if any(c.words < 0 for c in board.chapters):
        raise ValueError("章节字数无效。")
    characters = {c.id for c in board.characters}
    plotlines = {p.id for p in board.plotlines}

    def require(values, valid):
        if not set(values) <= valid:
            raise ValueError("备份含无效引用。")

    for card in cards:
        require([e.chapter for e in card.evidence], chapters)
        if isinstance(card, (S.Character, S.Setting)):
            require(card.chapters, chapters)
        if isinstance(card, S.Character):
            require([s.chapter for s in card.arc_stages], chapters)
        if isinstance(card, S.Relationship):
            require([card.source, card.target], characters)
            require([c.chapter for c in card.changes], chapters)
        if isinstance(card, (S.Event, S.Plotline, S.Foreshadowing)):
            require(card.characters, characters)
        if isinstance(card, S.Event):
            require(card.plotlines, plotlines)
            require([card.chapter], chapters)
        if isinstance(card, S.Foreshadowing):
            require([card.plant.chapter, *(p.chapter for p in card.payoffs)], chapters)
    for chapter in board.chapters:
        require(chapter.characters, characters)
    for act in board.overview.acts:
        require([act.start, act.end], chapters)
        if act.start > act.end:
            raise ValueError("结构分段范围无效。")

    mapping = {old: new_id("c") for old in ids}
    for card in cards:
        card.id = mapping[card.id]
        if isinstance(card, S.Relationship):
            card.source, card.target = mapping[card.source], mapping[card.target]
        if isinstance(card, (S.Event, S.Plotline, S.Foreshadowing)):
            card.characters = [mapping[c] for c in card.characters]
        if isinstance(card, S.Event):
            card.plotlines = [mapping[p] for p in card.plotlines]
    for chapter in board.chapters:
        chapter.characters = [mapping[c] for c in chapter.characters]
        chapter.pov = mapping.get(chapter.pov, chapter.pov)
    return board


def _text(value: object) -> str:
    text = html.escape(str(value), quote=False)
    text = re.sub(r"([\\`*_{}\[\]()#+.!|>~-])", r"\\\1", text)
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "<br>")


def markdown(board: S.Board) -> str:
    lines = [f"# {_text(board.book.title)} · 拆书笔记", ""]
    names = {c.id: c.name for c in board.characters}

    def people(ids):
        return "、".join(names.get(i, "已删除的人物") for i in ids)

    def field(label, value):
        if isinstance(value, list):
            value = "、".join(str(v) for v in value)
        if value:
            lines.extend([f"**{label}**：{_text(value)}", ""])

    def section(title):
        lines.extend([f"## {title}", ""])

    def table(headers, rows):
        if not rows:
            return
        lines.extend(["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"])
        lines.extend("| " + " | ".join(_text(c) for c in row) + " |" for row in rows)
        lines.append("")

    def evidence(card):
        if card.evidence:
            lines.extend(["**原文印证**", ""])
            for e in card.evidence:
                lines.extend([f"> 第 {e.chapter} 章：{_text(e.quote)}", ""])

    field("作者", board.book.author)
    field("一句话故事", board.overview.logline)
    field("梗概", board.overview.synopsis)
    field("题材", board.overview.genres)
    field("主题", board.overview.themes)
    field("写法", board.overview.style)
    section("结构分段")
    table(["阶段", "章节范围", "内容"], [(a.title, f"{a.start}–{a.end}", a.summary) for a in board.overview.acts])
    section("人物")
    for c in sorted(board.characters, key=lambda c: -c.importance):
        lines.extend([f"### {_text(c.name)}", ""])
        for label, value in (("别名", c.aliases), ("身份", c.identity), ("印象", c.summary),
                             ("性格", c.personality), ("动机", c.motivation), ("矛盾", c.conflict),
                             ("外貌", c.appearance), ("背景", c.background), ("能力", c.abilities),
                             ("阵营", c.faction), ("人物弧光", c.arc), ("出场章节", c.chapters)):
            field(label, value)
        table(["章节", "弧光节点", "状态"], [(s.chapter, s.title, s.state) for s in c.arc_stages])
        related = [r for r in board.relationships if c.id in (r.source, r.target)]
        if related:
            lines.extend(["**关系列表**", ""])
            for r in related:
                lines.append(f"- {_text(people([r.source, r.target]))}：{_text(r.label or RELATIONS[r.category])}")
            lines.append("")
        evidence(c)
    section("人物关系")
    table(["人物", "关系", "说明", "变化"], [
        (people([r.source, r.target]), r.label or RELATIONS[r.category], r.description,
         "；".join(f"第 {c.chapter} 章：{c.note}" for c in r.changes)) for r in board.relationships])
    section("剧情线")

    def events_table(events):
        table(["章节", "节拍", "事件", "参与人物"], [
            (e.chapter, BEATS[e.beat], e.title + ("：" + e.summary if e.summary else ""), people(e.characters))
            for e in sorted(events, key=lambda e: e.chapter)])

    for p in board.plotlines:
        lines.extend([f"### {_text(p.title)}", ""])
        field("类型", {"main": "主线", "sub": "支线", "hidden": "暗线"}[p.type])
        field("概述", p.summary)
        field("悬念", p.question)
        field("状态", {"open": "未展开", "ongoing": "进行中", "resolved": "已收束"}[p.status])
        field("人物", people(p.characters))
        events_table([e for e in board.events if p.id in e.plotlines])
        evidence(p)
    unassigned = [e for e in board.events if not e.plotlines]
    if unassigned:
        lines.extend(["### 未归入剧情线的事件", ""])
        events_table(unassigned)
    section("伏笔")
    table(["名称", "埋下", "回收", "状态"], [
        (f.title, f"第 {f.plant.chapter} 章：{f.plant.detail}",
         "；".join(f"第 {p.chapter} 章：{p.detail}" for p in f.payoffs), STATUS[f.status]) for f in board.foreshadowings])
    for f in board.foreshadowings:
        if f.description or f.characters or f.evidence:
            lines.extend([f"### {_text(f.title)}", ""])
            field("说明", f.description)
            field("人物", people(f.characters))
            evidence(f)
    section("设定")
    for category, title in CATEGORIES.items():
        settings = [s for s in board.settings if s.category == category]
        if settings:
            lines.extend([f"### {title}", ""])
        for s in settings:
            lines.extend([f"#### {_text(s.name)}", ""])
            field("说明", s.description)
            field("章节", s.chapters)
            evidence(s)
    section("章节概要")
    for c in board.chapters:
        lines.extend([f"### 第 {c.index} 章 · {_text(c.title)}", ""])
        field("概要", c.summary)
        field("视角", names.get(c.pov, c.pov))
        field("出场人物", people(c.characters))
        field("张力", str(c.tension))
    return "\n".join(lines).rstrip() + "\n"
