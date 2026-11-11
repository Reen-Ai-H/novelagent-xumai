import { createContext, useContext, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import type { Board, Card, CardKind, Role } from "./api";
import { charColor, sealChar, type BoardIndex } from "./lib";

/** 角色印：主要人物用实心（白文），次要人物用线框（朱文）。不使用任何具象头像。 */
export function Seal({ name, role = "supporting", size = 44 }: { name: string; role?: Role; size?: number }) {
  const glyph = useContext(BoardContext)?.idx.glyph.get(name) ?? sealChar(name);
  const color = charColor(name, role);
  const solid = role === "protagonist" || role === "antagonist" || role === "major";
  return (
    <span
      className={`seal ${solid ? "solid" : ""}`}
      style={{ width: size, height: size, fontSize: size * 0.52, ["--seal" as string]: color }}
      aria-hidden
    >
      {glyph}
    </span>
  );
}

export function Tag({ children, tone }: { children: ReactNode; tone?: "accent" | "muted" | "ok" }) {
  return <span className={`tag ${tone ?? ""}`}>{children}</span>;
}

export function Ch({ n, onClick }: { n: number; onClick?: () => void }) {
  return onClick
    ? <button className="ch link" onClick={onClick}>第 {n} 章</button>
    : <span className="ch">第 {n} 章</span>;
}

export function Empty({ title, hint, action }: { title: string; hint?: string; action?: ReactNode }) {
  return (
    <div className="empty">
      <div className="empty-title">{title}</div>
      {hint && <p>{hint}</p>}
      {action}
    </div>
  );
}

export function Drawer({ title, onClose, children, footer, wide }: {
  title: ReactNode; onClose: () => void; children: ReactNode; footer?: ReactNode; wide?: boolean;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="scrim" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <aside className={`drawer ${wide ? "wide" : ""}`} role="dialog" aria-modal>
        <header className="drawer-head">
          <div className="drawer-title">{title}</div>
          <button className="icon-btn" onClick={onClose} aria-label="关闭">✕</button>
        </header>
        <div className="drawer-body">{children}</div>
        {footer && <footer className="drawer-foot">{footer}</footer>}
      </aside>
    </div>
  );
}

export function Modal({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="scrim center" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal" role="dialog" aria-modal>
        <header className="drawer-head">
          <div className="drawer-title">{title}</div>
          <button className="icon-btn" onClick={onClose} aria-label="关闭">✕</button>
        </header>
        {children}
      </div>
    </div>
  );
}

/** 容器宽度，供 SVG 图表按真实像素排版。 */
export function useWidth<T extends HTMLElement>(): [React.RefObject<T>, number] {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    if (!ref.current) return;
    // 先同步量一次，首帧就有图；之后再跟随尺寸变化。
    setWidth(Math.floor(ref.current.getBoundingClientRect().width));
    const observer = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)));
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, []);
  return [ref, width];
}

// ---------- 轻提示 ----------
type ToastFn = (message: string, tone?: "ok" | "error") => void;
let pushToast: ToastFn = () => {};
export const toast: ToastFn = (m, t) => pushToast(m, t);

export function Toaster() {
  const [items, setItems] = useState<{ id: number; message: string; tone: string }[]>([]);
  useEffect(() => {
    pushToast = (message, tone = "ok") => {
      const id = Date.now() + Math.random();
      setItems((list) => [...list, { id, message, tone }]);
      setTimeout(() => setItems((list) => list.filter((i) => i.id !== id)), 3200);
    };
  }, []);
  return (
    <div className="toasts" aria-live="polite">
      {items.map((i) => <div key={i.id} className={`toast ${i.tone}`}>{i.message}</div>)}
    </div>
  );
}

// ---------- 作品页上下文 ----------
export interface BoardCtx {
  board: Board;
  idx: BoardIndex;
  reload: () => Promise<void>;
  open: (card: Card) => void;
  create: (kind: CardKind, preset?: Record<string, unknown>) => void;
  read: (chapter: number) => void;
}
export const BoardContext = createContext<BoardCtx | null>(null);
export function useBoard(): BoardCtx {
  const ctx = useContext(BoardContext);
  if (!ctx) throw new Error("useBoard 必须在作品页内使用");
  return ctx;
}
