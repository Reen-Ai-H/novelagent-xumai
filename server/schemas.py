"""公开数据契约：前端、管线、存储共用这一份定义。

约定：
- chapter 一律是从 1 开始的章节序号。
- 卡片之间用 id 互相引用；模型只输出名字，由管线负责映射为 id。
- origin=ai 且 user_edited=false 的卡片可以被重新分析覆盖；用户改过的永不覆盖。
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator

Score = Annotated[int, Field(ge=0, le=100)]
Weight = Annotated[int, Field(ge=1, le=5)]


class Model(BaseModel):
    model_config = ConfigDict(extra="ignore")


class Evidence(Model):
    """可回到原文的最小引用。quote 必须是该章原文的连续片段。"""

    chapter: int = Field(ge=1)
    quote: str = Field(max_length=200)


class CardBase(Model):
    id: str = ""
    origin: Literal["ai", "user"] = "ai"
    user_edited: bool = False
    evidence: list[Evidence] = []


# ---------- 六种卡片 ----------

CharacterRole = Literal["protagonist", "antagonist", "major", "supporting", "minor"]


class ArcStage(Model):
    chapter: int = Field(ge=1)
    title: str
    state: str = ""


class Character(CardBase):
    kind: Literal["character"] = "character"
    name: str
    aliases: list[str] = []
    role: CharacterRole = "supporting"
    identity: str = ""  # 一句话身份：荣国府嫡孙
    summary: str = ""  # 一句话人物印象
    personality: list[str] = []  # 性格标签
    motivation: str = ""
    conflict: str = ""  # 内在矛盾
    appearance: str = ""
    background: str = ""
    abilities: list[str] = []
    faction: str = ""
    arc: str = ""  # 人物弧光概述
    arc_stages: list[ArcStage] = []
    chapters: list[int] = []  # 出场章节
    importance: Score = 50


RelationCategory = Literal[
    "family", "romance", "friend", "ally", "mentor", "servant", "rival", "enemy", "other"
]


class RelationChange(Model):
    chapter: int = Field(ge=1)
    note: str


class Relationship(CardBase):
    kind: Literal["relationship"] = "relationship"
    source: str  # character id
    target: str  # character id
    category: RelationCategory = "other"
    label: str = ""  # 表兄妹 / 主仆 / 死敌
    description: str = ""
    strength: Weight = 3
    changes: list[RelationChange] = []


class Plotline(CardBase):
    kind: Literal["plotline"] = "plotline"
    title: str
    type: Literal["main", "sub", "hidden"] = "sub"
    summary: str = ""
    question: str = ""  # 这条线让读者追问的核心悬念
    status: Literal["open", "ongoing", "resolved"] = "ongoing"
    characters: list[str] = []


Beat = Literal["setup", "inciting", "development", "turn", "climax", "resolution"]


class Event(CardBase):
    kind: Literal["event"] = "event"
    chapter: int = Field(ge=1)
    title: str
    summary: str = ""
    beat: Beat = "development"
    weight: Weight = 3
    plotlines: list[str] = []
    characters: list[str] = []


class ForeshadowPoint(Model):
    chapter: int = Field(ge=1)
    detail: str


class Foreshadowing(CardBase):
    kind: Literal["foreshadowing"] = "foreshadowing"
    title: str
    description: str = ""
    plant: ForeshadowPoint
    payoffs: list[ForeshadowPoint] = []
    status: Literal["open", "partial", "resolved"] = "open"
    characters: list[str] = []


class Setting(CardBase):
    kind: Literal["setting"] = "setting"
    name: str
    category: Literal["location", "faction", "item", "rule", "concept"] = "concept"
    description: str = ""
    chapters: list[int] = []


Card = Annotated[
    Union[Character, Relationship, Plotline, Event, Foreshadowing, Setting],
    Field(discriminator="kind"),
]
CardKind = Literal["character", "relationship", "plotline", "event", "foreshadowing", "setting"]
CARD_MODELS: dict[str, type[CardBase]] = {
    "character": Character,
    "relationship": Relationship,
    "plotline": Plotline,
    "event": Event,
    "foreshadowing": Foreshadowing,
    "setting": Setting,
}


# ---------- 作品、章节、任务 ----------


class Act(Model):
    title: str
    start: int = Field(ge=1)
    end: int = Field(ge=1)
    summary: str = ""


class Overview(Model):
    logline: str = ""  # 一句话故事
    synopsis: str = ""
    genres: list[str] = []
    themes: list[str] = []
    style: str = ""  # 文风与叙事特点
    acts: list[Act] = []


class ChapterDigest(Model):
    index: int = Field(ge=1)
    title: str
    words: int = 0
    summary: str = ""
    tension: Score = 0
    pov: str = ""
    characters: list[str] = []  # character id


BookStatus = Literal["draft", "queued", "analyzing", "ready", "failed"]
Stage = Literal["queued", "extract", "cast", "plot", "threads", "finalize", "done", "failed"]


class Job(Model):
    id: str
    status: Literal["queued", "running", "done", "failed", "cancelled"]
    stage: Stage = "queued"
    done: int = 0
    total: int = 0
    message: str = ""
    error: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    provider: str = ""
    model: str = ""


class Book(Model):
    id: str
    title: str
    author: str = ""
    source_kind: Literal["reference", "own"] = "reference"
    status: BookStatus = "draft"
    word_count: int = 0
    chapter_count: int = 0
    character_count: int = 0
    logline: str = ""
    is_demo: bool = False
    created_at: str = ""
    updated_at: str = ""
    job: Job | None = None
    warnings: list[str] | None = None  # 仅导入响应填写，不持久化。


class Board(Model):
    """作品总览页一次取完的全部数据。"""

    book: Book
    overview: Overview
    chapters: list[ChapterDigest]
    characters: list[Character]
    relationships: list[Relationship]
    plotlines: list[Plotline]
    events: list[Event]
    foreshadowings: list[Foreshadowing]
    settings: list[Setting]


class ChapterText(Model):
    index: int
    title: str
    content: str
    words: int


class BoardExport(Model):
    model_config = ConfigDict(extra="forbid")
    format: Literal["xumai-board"]
    version: Literal[1]
    exported_at: datetime
    board: Board

    @field_validator("version", mode="before")
    @classmethod
    def validate_version(cls, value: object) -> int:
        if type(value) is not int or value != 1:
            raise ValueError("不支持的备份版本。")
        return value


def _chapter_title(value: object) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 200:
        raise ValueError("章节标题须为 1 至 200 个字符。")
    if "\n" in value or "\r" in value:
        raise ValueError("章节标题不能包含换行。")
    return value.strip()


class ChapterPatch(Model):
    title: str

    _validate_title = field_validator("title", mode="before")(_chapter_title)


class ChapterSplit(Model):
    """offset 按 Python Unicode 字符计数，不是 UTF-16 代码单元。"""

    offset: int
    title: str | None = None

    @field_validator("offset", mode="before")
    @classmethod
    def validate_offset(cls, value: object) -> int:
        if type(value) is not int or value <= 0:
            raise ValueError("拆分位置须为大于 0 的整数。")
        return value

    @field_validator("title", mode="before")
    @classmethod
    def validate_title(cls, value: object) -> str | None:
        return None if value is None else _chapter_title(value)


class BookPatch(Model):
    title: str | None = None
    author: str | None = None
    source_kind: Literal["reference", "own"] | None = None
    overview: Overview | None = None


class RuntimeInfo(Model):
    provider: str
    model: str
    ready: bool
    auth_mode: Literal["local", "accounts"] = "local"


class AuthCredentials(Model):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=8, max_length=1024, repr=False)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        import re
        value = value.strip().lower()
        if not re.fullmatch(r"[^\s@]+@[^\s@.]+(?:\.[^\s@.]+)+", value):
            raise ValueError("请输入有效的邮箱地址。")
        return value


class User(Model):
    id: str
    email: str
    created_at: str = ""


class AnalysisEstimate(Model):
    """粗估：约 0.7 token/汉字；包含切窗、综合及归并，不含重试和输出 token。"""

    chapters: int = Field(ge=0)
    chars: int = Field(ge=0)
    calls: int = Field(ge=0)
    prompt_tokens_estimate: int = Field(ge=0)
