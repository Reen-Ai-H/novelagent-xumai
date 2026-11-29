import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, resetDemo, STATIC_DEMO, type Book, type RuntimeInfo } from "../api";
import { colorOf, formatWords, timeAgo } from "../lib";
import { Mountains } from "../board/Hero";
import { Empty, Modal, toast } from "../ui";

const STATUS: Record<Book["status"], string> = {
  draft: "待拆解", queued: "排队中", analyzing: "拆解中", ready: "", failed: "拆解中断",
};

/** 独立的书架页（/shelf）。首页底部也嵌着同一个书架。 */
export function Library() {
  const [runtime, setRuntime] = useState<RuntimeInfo | null>(null);
  const [importing, setImporting] = useState(false);
  useEffect(() => { if (!STATIC_DEMO) api.runtime().then(setRuntime).catch(() => {}); }, []);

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
          {STATIC_DEMO && <span className="runtime demo"><i />在线演示</span>}
        </div>
      </header>
      <main className="page library">
        <section className="hero">
          <div>
            <h1>我的<em>书架</em></h1>
            <p>每一本书都是一张展开的图：人物、关系、剧情线与伏笔。点开任意一本继续看，或者再放一本进来。</p>
          </div>
          <button className="btn primary lg" onClick={() => setImporting(true)}>＋ 导入一本书</button>
        </section>
        {runtime && !runtime.ready && (
          <div className="notice">还没有可用的模型，导入后暂时无法拆解。请在项目根目录的 <code>.env</code> 中填写 API Key 后重启服务。</div>
        )}
        <Shelf onImport={() => setImporting(true)} />
      </main>
      {importing && <ImportDialog onClose={() => setImporting(false)} />}
    </>
  );
}

export function Shelf({ onImport }: { onImport: () => void }) {
  const [books, setBooks] = useState<Book[] | null>(null);
  const [error, setError] = useState("");
  const load = () => api.books().then((list) => { setBooks(list); setError(""); }).catch((e) => setError((e as Error).message));

  useEffect(() => {
    void load();
    const timer = setInterval(load, 4000); // 让书架上的拆解进度保持新鲜
    return () => clearInterval(timer);
  }, []);

  if (error) return <div className="notice error">{error}</div>;
  if (!books) return <div className="loading">正在整理书架……</div>;
  if (!books.length) {
    return (
      <Empty
        title="书架还是空的" hint="导入第一本书，几分钟后就能看到它的全貌。"
        action={STATIC_DEMO
          ? <button className="btn primary" onClick={async () => { await resetDemo(); void load(); }}>放回示例作品</button>
          : <button className="btn primary" onClick={onImport}>导入一本书</button>}
      />
    );
  }
  return (
    <div className="shelf">
      {books.map((b, i) => <BookCard key={b.id} book={b} delay={i * 0.06} />)}
      <button className="book-add" onClick={onImport}><span>＋</span>导入一本书</button>
    </div>
  );
}

/** 线装书封面：色纸封皮 + 竖排题签。不用图片，书名本身就是封面。悬停时随指针微微倾侧。 */
function BookCard({ book, delay }: { book: Book; delay: number }) {
  const job = book.job;
  const busy = book.status === "queued" || book.status === "analyzing";
  const percent = busy && job?.total ? Math.round((job.done / job.total) * 100) : 0;
  const [tilt, setTilt] = useState("");
  return (
    <Link
      to={`/book/${book.id}`} className="book" style={{ animationDelay: `${delay}s` }}
      onPointerMove={(e) => {
        const r = e.currentTarget.getBoundingClientRect();
        const x = (e.clientX - r.left) / r.width - 0.5, y = (e.clientY - r.top) / r.height - 0.5;
        setTilt(`perspective(700px) rotateY(${x * 14}deg) rotateX(${-y * 10}deg) translateY(-8px)`);
      }}
      onPointerLeave={() => setTilt("")}
    >
      <div className="cover" style={{ ["--cover" as string]: colorOf(book.title), transform: tilt || undefined }}>
        <div className="cover-thread" />
        <div className="cover-slip">{book.title.replace(/[（(].*$/, "").slice(0, 8)}</div>
        {book.is_demo && <span className="cover-flag">示例</span>}
        {busy && <div className="cover-progress"><i style={{ width: `${Math.max(percent, 4)}%` }} /></div>}
        <div className="cover-sheen" />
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

export function ImportDialog({ onClose }: { onClose: () => void }) {
  if (STATIC_DEMO) return <StaticImportNote onClose={onClose} />;
  return <ImportForm onClose={onClose} />;
}

function StaticImportNote({ onClose }: { onClose: () => void }) {
  return (
    <Modal title="导入一本书" onClose={onClose}>
      <div className="import">
        <p className="import-note">这是叙脉的<b>在线演示版</b>：可以浏览和修改示例作品，但不会上传或拆解你的小说——正文只该留在你自己的电脑上。</p>
        <p className="muted">在本地运行叙脉，就能导入 TXT、Word、PDF、EPUB 或 Markdown，并接入你自己的模型：</p>
        <pre className="import-code">{`uv venv .venv && uv pip install -r requirements.txt
cd web && npm install && npm run build && cd ..
python -m uvicorn server.main:app --port 8000`}</pre>
      </div>
      <footer className="drawer-foot">
        <a className="btn ghost" href="https://github.com/Reen-Ai-H/novelagent-xumai" target="_blank" rel="noreferrer">查看源代码</a>
        <span className="spacer" />
        <button className="btn primary" onClick={onClose}>好的</button>
      </footer>
    </Modal>
  );
}

function ImportForm({ onClose }: { onClose: () => void }) {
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
          <span className="drop-icon" aria-hidden>{file ? "✓" : "↥"}</span>
          {file
            ? <><b>{file.name}</b><small>{(file.size / 1024).toFixed(0)} KB · 点击更换</small></>
            : <><b>把文件拖到这里，或点击选择</b><small>支持 TXT、Word（DOCX）、PDF、EPUB、Markdown，最大 30MB</small></>}
        </div>
        {!file && (
          <>
            <div className="or">或者直接粘贴正文</div>
            <textarea value={text} onChange={(e) => setText(e.target.value)} rows={5} placeholder="粘贴小说正文。有「第一章」「第 1 回」这样的标题时会自动分章。" />
            {text.length > 0 && text.trim().length < 50 && <small className="muted">再多贴一些——至少 50 字才能开始。</small>}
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
