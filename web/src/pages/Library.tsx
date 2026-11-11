import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, type Book, type RuntimeInfo } from "../api";
import { colorOf, formatWords, timeAgo } from "../lib";
import { Mountains } from "../board/Hero";
import { Empty, Modal, toast } from "../ui";

const STATUS: Record<Book["status"], string> = {
  draft: "待拆解", queued: "排队中", analyzing: "拆解中", ready: "", failed: "拆解中断",
};

export function Library() {
  const [books, setBooks] = useState<Book[] | null>(null);
  const [runtime, setRuntime] = useState<RuntimeInfo | null>(null);
  const [importing, setImporting] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const load = () => api.books().then(setBooks).catch((e) => setError((e as Error).message));
    void load();
    api.runtime().then(setRuntime).catch(() => {});
    const timer = setInterval(load, 4000); // 让书架上的拆解进度保持新鲜
    return () => clearInterval(timer);
  }, []);

  return (
    <>
      <div className="lib-sky"><Mountains seed="叙脉" height={430} caption={false} /></div>
      <header className="topbar">
        <div className="page">
          <Link to="/" className="brand"><i className="brand-mark" />叙脉</Link>
          <span className="spacer" />
          {runtime && (
            <span className={`runtime ${runtime.ready ? "" : "off"}`} title="当前用于拆解的模型">
              <i />{runtime.ready ? `${runtime.provider} · ${runtime.model}` : "尚未配置模型"}
            </span>
          )}
        </div>
      </header>
      <main className="page library">
        <section className="hero">
          <div>
            <h1>把一本小说<em>看透</em></h1>
            <p>放进一本书——别人的名作，或你自己的稿子。叙脉会读完全文，把人物、关系、剧情线和伏笔摊开在一张图上；之后的每一张卡片，都可以由你改写。</p>
          </div>
          <button className="btn primary lg" onClick={() => setImporting(true)}>＋ 导入一本书</button>
        </section>

        {runtime && !runtime.ready && (
          <div className="notice">还没有可用的模型，导入后暂时无法拆解。请在项目根目录的 <code>.env</code> 中填写 API Key 后重启服务。</div>
        )}
        {error && <div className="notice error">{error}</div>}

        {books && books.length > 0 && (
          <div className="shelf">
            {books.map((b) => <BookCard key={b.id} book={b} />)}
            <button className="book-add" onClick={() => setImporting(true)}><span>＋</span>导入一本书</button>
          </div>
        )}
        {books && !books.length && <Empty title="书架还是空的" hint="导入第一本书，几分钟后就能看到它的全貌。" action={<button className="btn primary" onClick={() => setImporting(true)}>导入一本书</button>} />}
        {!books && !error && <div className="loading">正在整理书架……</div>}
      </main>
      {importing && <ImportDialog onClose={() => setImporting(false)} />}
    </>
  );
}

/** 线装书封面：色纸封皮 + 竖排题签。不用图片，书名本身就是封面。 */
function BookCard({ book }: { book: Book }) {
  const job = book.job;
  const busy = book.status === "queued" || book.status === "analyzing";
  const percent = busy && job?.total ? Math.round((job.done / job.total) * 100) : 0;
  return (
    <Link to={`/book/${book.id}`} className="book">
      <div className="cover" style={{ ["--cover" as string]: colorOf(book.title) }}>
        <div className="cover-thread" />
        <div className="cover-slip">{book.title.replace(/[（(].*$/, "").slice(0, 8)}</div>
        {book.is_demo && <span className="cover-flag">示例</span>}
        {busy && <div className="cover-progress"><i style={{ width: `${Math.max(percent, 4)}%` }} /></div>}
      </div>
      <div className="book-info">
        <b>{book.title}</b>
        <small>{book.author || (book.source_kind === "own" ? "我的作品" : "佚名")}</small>
        {STATUS[book.status]
          ? <span className={`book-status ${book.status}`}>{STATUS[book.status]}{busy && job?.total ? ` ${job.done}/${job.total}` : ""}</span>
          : <small>{book.chapter_count} 章 · {formatWords(book.word_count)} · {book.character_count} 人</small>}
        <small className="faint">{timeAgo(book.updated_at)}</small>
      </div>
    </Link>
  );
}

function ImportDialog({ onClose }: { onClose: () => void }) {
  const navigate = useNavigate();
  const input = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [text, setText] = useState("");
  const [title, setTitle] = useState("");
  const [author, setAuthor] = useState("");
  const [kind, setKind] = useState<"reference" | "own">("reference");
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);

  const pick = (f: File | undefined) => {
    if (!f) return;
    setFile(f);
    setText("");
    if (!title) setTitle(f.name.replace(/\.[^.]+$/, ""));
  };

  async function submit() {
    setBusy(true);
    const form = new FormData();
    if (file) form.append("file", file); else form.append("text", text);
    form.append("title", title);
    form.append("author", author);
    form.append("source_kind", kind);
    try {
      const book = await api.importBook(form);
      navigate(`/book/${book.id}`);
    } catch (e) {
      toast((e as Error).message, "error");
      setBusy(false);
    }
  }

  return (
    <Modal title="导入一本书" onClose={onClose}>
      <div className="import">
        <div
          className={`drop ${over ? "over" : ""} ${file ? "has" : ""}`}
          onDragOver={(e) => { e.preventDefault(); setOver(true); }}
          onDragLeave={() => setOver(false)}
          onDrop={(e) => { e.preventDefault(); setOver(false); pick(e.dataTransfer.files[0]); }}
          onClick={() => input.current?.click()}
          role="button" tabIndex={0}
          onKeyDown={(e) => e.key === "Enter" && input.current?.click()}
        >
          <input ref={input} type="file" accept=".txt,.md,.markdown,.docx,.epub,.pdf" hidden onChange={(e) => pick(e.target.files?.[0])} />
          {file
            ? <><b>{file.name}</b><small>{(file.size / 1024).toFixed(0)} KB · 点击更换</small></>
            : <><b>把文件拖到这里，或点击选择</b><small>支持 TXT、Word（DOCX）、PDF、EPUB、Markdown，最大 30MB</small></>}
        </div>
        {!file && (
          <>
            <div className="or">或者直接粘贴正文</div>
            <textarea value={text} onChange={(e) => setText(e.target.value)} rows={5} placeholder="粘贴小说正文。有「第一章」「第 1 回」这样的标题时会自动分章。" />
          </>
        )}
        <div className="import-row">
          <label className="field"><span>书名</span><input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="留空则自动识别" /></label>
          <label className="field"><span>作者</span><input value={author} onChange={(e) => setAuthor(e.target.value)} placeholder="可不填" /></label>
        </div>
        <div className="seg" role="radiogroup" aria-label="作品来源">
          <button role="radio" aria-checked={kind === "reference"} className={kind === "reference" ? "on" : ""} onClick={() => setKind("reference")}>
            <b>参考作品</b><small>拆解别人的书，学习它的结构</small>
          </button>
          <button role="radio" aria-checked={kind === "own"} className={kind === "own" ? "on" : ""} onClick={() => setKind("own")}>
            <b>我的作品</b><small>整理自己的稿子，维护设定</small>
          </button>
        </div>
      </div>
      <footer className="drawer-foot">
        <span className="muted">导入后先核对分章，确认了才会开始拆解。</span>
        <span className="spacer" />
        <button className="btn ghost" onClick={onClose}>取消</button>
        <button className="btn primary" disabled={busy || (!file && text.trim().length < 50)} onClick={submit}>{busy ? "正在导入…" : "导入"}</button>
      </footer>
    </Modal>
  );
}
