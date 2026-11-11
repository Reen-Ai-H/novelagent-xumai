"""HTTP 接口。只做参数校验、归属检查和错误翻译，业务都在 store / ingest / pipeline。"""

from __future__ import annotations

from typing import Annotated, Any, Callable, Literal

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Path, Request, UploadFile
from fastapi.responses import Response

from . import ingest, export
from . import schemas as S
from .auth import current_user
from .pipeline.estimate import estimate as estimate_analysis
from .store import ChapterConflict, ChapterEditError, NotFound, Store

router = APIRouter(prefix="/api")
ChapterIndex = Annotated[int, Path(ge=1)]


def get_store(request: Request) -> Store:
    return request.app.state.store


def _404(exc: NotFound) -> HTTPException:
    return HTTPException(404, "没有找到这部作品或这张卡片。")


@router.get("/runtime", response_model=S.RuntimeInfo)
def runtime(request: Request) -> S.RuntimeInfo:
    llm = request.app.state.llm
    return S.RuntimeInfo(provider=getattr(llm, "provider", "unavailable"),
                         model=getattr(llm, "model", ""), ready=llm is not None,
                         auth_mode=request.app.state.settings.auth_mode)


@router.get("/books", response_model=list[S.Book])
def list_books(store: Store = Depends(get_store), user: str = Depends(current_user)) -> list[S.Book]:
    return store.list_books(user)


@router.post("/books", response_model=S.Book, status_code=201)
async def import_book(
    request: Request,
    file: UploadFile | None = File(default=None),
    text: str = Form(default=""),
    title: str = Form(default=""),
    author: str = Form(default=""),
    source_kind: str = Form(default="reference"),
    store: Store = Depends(get_store),
    user: str = Depends(current_user),
) -> S.Book:
    """导入一本书并切好章节，状态为 draft；确认无误后再调 analyze。"""

    filename = ""
    settings = request.app.state.settings
    try:
        if file is not None and file.filename:
            raw = await file.read(settings.max_upload_bytes + 1)
            if len(raw) > settings.max_upload_bytes:
                raise ingest.IngestError("文件超过 30MB，请拆分后导入。")
            filename, text = file.filename, ingest.decode_upload(file.filename, raw)
        chapters, warnings = ingest.split_chapters_with_warnings(text)
    except ingest.IngestError as exc:
        raise HTTPException(422, str(exc)) from None
    book_id = store.create_book(
        user, title.strip() or ingest.guess_title(filename, text), chapters,
        author=author.strip(), source_kind="own" if source_kind == "own" else "reference",
    )
    book = store.get_book(user, book_id)
    book.warnings = warnings
    return book


@router.post("/books/import-board", response_model=S.Book, status_code=201)
async def import_board(request: Request, file: UploadFile = File(...),
                       store: Store = Depends(get_store), user: str = Depends(current_user)) -> S.Book:
    raw = await file.read(request.app.state.settings.max_upload_bytes + 1)
    if len(raw) > request.app.state.settings.max_upload_bytes:
        raise HTTPException(422, "备份超过上传大小限制。")
    try:
        restored = export.restore(raw)
    except (ValueError, RecursionError):
        raise HTTPException(422, "备份文件无效，请检查格式、版本和内部引用。") from None
    book_id = store.import_board(user, restored)
    return store.get_book(user, book_id)


@router.get("/books/{book_id}/export")
def export_board(book_id: str, response: Response, format: Literal["md", "json"] = "md",
                 store: Store = Depends(get_store), user: str = Depends(current_user)) -> Response:
    try:
        data = store.board(user, book_id)
    except NotFound as exc:
        raise _404(exc) from None
    content = export.markdown(data) if format == "md" else export.envelope(data).model_dump_json(indent=2)
    return Response(content, media_type="text/markdown" if format == "md" else "application/json",
                    headers={**dict(response.headers), "Content-Disposition": export.attachment(data.book.title, format),
                             "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})


@router.get("/books/{book_id}", response_model=S.Book)
def get_book(book_id: str, store: Store = Depends(get_store), user: str = Depends(current_user)) -> S.Book:
    try:
        return store.get_book(user, book_id)
    except NotFound as exc:
        raise _404(exc) from None


@router.patch("/books/{book_id}", response_model=S.Book)
def patch_book(book_id: str, patch: S.BookPatch, store: Store = Depends(get_store),
               user: str = Depends(current_user)) -> S.Book:
    try:
        return store.patch_book(user, book_id, patch)
    except NotFound as exc:
        raise _404(exc) from None


@router.delete("/books/{book_id}", status_code=204)
def delete_book(book_id: str, store: Store = Depends(get_store), user: str = Depends(current_user)) -> None:
    try:
        store.cancel_job(user, book_id)
        store.delete_book(user, book_id)
    except NotFound as exc:
        raise _404(exc) from None


@router.post("/books/{book_id}/analyze", response_model=S.Job)
def analyze(book_id: str, fresh: bool = False, store: Store = Depends(get_store),
            user: str = Depends(current_user)) -> S.Job:
    """排队拆解。fresh=true 时丢弃已缓存的单章结果、整本重读；默认只补未读完的章节。"""

    try:
        book = store.get_book(user, book_id)
        if not store.has_text(user, book_id):
            message = "示例作品不附带正文，无法重新拆解。" if book.is_demo else "这部作品没有正文，无法拆解。"
            raise HTTPException(409, message)
        if fresh and book.status not in ("queued", "analyzing"):
            store.clear_extractions(book_id)
        return store.enqueue_job(user, book_id)
    except NotFound as exc:
        raise _404(exc) from None


@router.post("/books/{book_id}/cancel", response_model=S.Book)
def cancel(book_id: str, store: Store = Depends(get_store), user: str = Depends(current_user)) -> S.Book:
    try:
        store.cancel_job(user, book_id)
        return store.get_book(user, book_id)
    except NotFound as exc:
        raise _404(exc) from None


@router.get("/books/{book_id}/board", response_model=S.Board)
def board(book_id: str, store: Store = Depends(get_store), user: str = Depends(current_user)) -> S.Board:
    try:
        return store.board(user, book_id)
    except NotFound as exc:
        raise _404(exc) from None


@router.get("/books/{book_id}/estimate", response_model=S.AnalysisEstimate)
def estimate(book_id: str, request: Request, store: Store = Depends(get_store),
             user: str = Depends(current_user)) -> S.AnalysisEstimate:
    """费用粗估：约 0.7 token/汉字，复用成功章节缓存；不含重试和输出 token，非实际账单。"""
    try:
        store.get_book(user, book_id)
        return estimate_analysis(store.chapters_raw(book_id), request.app.state.settings)
    except NotFound as exc:
        raise _404(exc) from None


@router.get("/books/{book_id}/chapters/{index}", response_model=S.ChapterText)
def chapter(book_id: str, index: int, store: Store = Depends(get_store),
            user: str = Depends(current_user)) -> S.ChapterText:
    try:
        return store.chapter_text(user, book_id, index)
    except NotFound as exc:
        raise _404(exc) from None


def _edit_chapter(operation: Callable[[], S.Book]) -> S.Book:
    try:
        return operation()
    except NotFound:
        raise HTTPException(404, "没有找到这部作品或这个章节。") from None
    except ChapterConflict as exc:
        raise HTTPException(409, str(exc)) from None
    except ChapterEditError as exc:
        raise HTTPException(422, str(exc)) from None


@router.patch("/books/{book_id}/chapters/{index}", response_model=S.Book)
def patch_chapter(book_id: str, index: ChapterIndex, patch: S.ChapterPatch,
                  store: Store = Depends(get_store), user: str = Depends(current_user)) -> S.Book:
    return _edit_chapter(lambda: store.patch_chapter(user, book_id, index, patch.title))


@router.post("/books/{book_id}/chapters/{index}/merge", response_model=S.Book)
def merge_chapter(book_id: str, index: ChapterIndex, store: Store = Depends(get_store),
                  user: str = Depends(current_user)) -> S.Book:
    return _edit_chapter(lambda: store.merge_chapter(user, book_id, index))


@router.post("/books/{book_id}/chapters/{index}/split", response_model=S.Book)
def split_chapter(book_id: str, index: ChapterIndex, split: S.ChapterSplit,
                  store: Store = Depends(get_store), user: str = Depends(current_user)) -> S.Book:
    return _edit_chapter(lambda: store.split_chapter(user, book_id, index, split.offset, split.title))


@router.delete("/books/{book_id}/chapters/{index}", response_model=S.Book)
def delete_chapter(book_id: str, index: ChapterIndex, store: Store = Depends(get_store),
                   user: str = Depends(current_user)) -> S.Book:
    return _edit_chapter(lambda: store.delete_chapter(user, book_id, index))


@router.post("/books/{book_id}/cards", response_model=S.Card, status_code=201)
def create_card(book_id: str, card: S.Card, store: Store = Depends(get_store),
                user: str = Depends(current_user)) -> Any:
    card.id, card.origin, card.user_edited = "", "user", True
    try:
        return store.create_card(user, book_id, card)
    except NotFound as exc:
        raise _404(exc) from None


@router.patch("/books/{book_id}/cards/{card_id}", response_model=S.Card)
def patch_card(book_id: str, card_id: str, patch: dict[str, Any] = Body(...),
               store: Store = Depends(get_store), user: str = Depends(current_user)) -> Any:
    """局部更新：只传要改的字段。合并后按卡片类型整体校验，非法值返回 422。"""

    try:
        return store.patch_card(user, book_id, card_id, patch)
    except NotFound as exc:
        raise _404(exc) from None
    except ValueError as exc:
        raise HTTPException(422, "卡片内容不符合格式要求。") from exc


@router.delete("/books/{book_id}/cards/{card_id}", status_code=204)
def delete_card(book_id: str, card_id: str, store: Store = Depends(get_store),
                user: str = Depends(current_user)) -> None:
    try:
        store.delete_card(user, book_id, card_id)
    except NotFound as exc:
        raise _404(exc) from None
