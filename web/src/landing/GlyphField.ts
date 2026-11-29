/**
 * 字粒场：上千个汉字粒子，随滚动在几幕「场景」之间流动重组。
 * 每个粒子在每一幕都有一个目标（位置、字号、透明度、颜色、可选的字），
 * 滚动只决定「此刻处于哪两幕之间、走了多远」，粒子用弹簧追向插值后的目标，
 * 所以来回拖动滚动条时画面始终连贯，不会跳帧。
 *
 * 绘制走预渲染字图集（每种颜色一张），每帧只做 drawImage，千级粒子也能稳定 60 帧。
 */
export const COLORS = ["#efe9dc", "#ecc98a", "#ee6247", "#86aeea", "#72c9a9", "#c7a0e3"] as const;
export const INK = 0, GOLD = 1, CINNABAR = 2, BLUE = 3, GREEN = 4, VIOLET = 5;

export interface Target { x: number; y: number; s: number; a: number; c: number; g?: number }
export interface Pointer { x: number; y: number; active: boolean }
export interface OverlayInfo { alpha: number; local: number; time: number; pointer: Pointer; w: number; h: number }
export interface Scene {
  targets: Target[];
  /** 静止时的漂浮幅度（像素）。 */
  drift?: number;
  /** 指针附近的粒子被推开并提亮（「灯」）。 */
  lamp?: boolean;
  /** 停留阶段按进度改色，例如逐章「读过」变金。 */
  tint?: (k: number, local: number) => number | undefined;
  overlay?: (ctx: CanvasRenderingContext2D, info: OverlayInfo) => void;
}
export type GlyphOf = (ch: string) => number;
export type SceneBuilder = (w: number, h: number, n: number, glyph: GlyphOf) => Scene;

const clamp = (v: number, a = 0, b = 1) => Math.min(Math.max(v, a), b);
const smooth = (t: number) => t * t * (3 - 2 * t);

export class GlyphField {
  private ctx: CanvasRenderingContext2D;
  private dpr = Math.min(window.devicePixelRatio || 1, 2);
  private w = 0;
  private h = 0;
  private glyphs: string[];
  private index = new Map<string, number>();
  private atlas: HTMLCanvasElement[] = [];
  private cell = 40;
  private cols = 1;
  private x: Float32Array;
  private y: Float32Array;
  private ox: Float32Array;
  private oy: Float32Array;
  private al: Float32Array;
  private seed: Float32Array;
  private base: Uint16Array;
  private scenes: Scene[] = [];
  private raf = 0;
  private last = 0;
  private time = 0;
  private shown = 0;
  private goal = 0;
  private local: number[] = [];
  private ready = false;
  private visible = true;
  readonly reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  pointer: Pointer = { x: -9999, y: -9999, active: false };

  constructor(private canvas: HTMLCanvasElement, pool: string[], private builders: SceneBuilder[], readonly n: number) {
    this.ctx = canvas.getContext("2d")!;
    this.glyphs = [...new Set(pool)];
    this.glyphs.forEach((g, i) => this.index.set(g, i));
    this.x = new Float32Array(n);
    this.y = new Float32Array(n);
    this.ox = new Float32Array(n);
    this.oy = new Float32Array(n);
    this.al = new Float32Array(n);
    this.seed = new Float32Array(n);
    this.base = new Uint16Array(n);
    for (let k = 0; k < n; k++) {
      this.seed[k] = Math.random();
      this.base[k] = this.index.get(pool[k % pool.length]) ?? 0;
    }
  }

  /** 字体加载完再画字图集，否则会画成系统字体。 */
  async start() {
    const font = `500 32px "Noto Serif SC"`;
    try {
      await Promise.race([document.fonts.load(font, this.glyphs.join("")), new Promise((r) => setTimeout(r, 2500))]);
    } catch { /* 字体失败就用回退字体 */ }
    this.buildAtlas();
    this.resize();
    // 开场：粒子从画面下方的雾里升起。
    for (let k = 0; k < this.n; k++) {
      this.x[k] = this.w * (0.2 + Math.random() * 0.6);
      this.y[k] = this.h * (0.9 + Math.random() * 0.5);
    }
    this.ready = true;
    this.last = performance.now();
    this.loop();
  }

  stop() { cancelAnimationFrame(this.raf); this.raf = 0; }

  setVisible(v: boolean) {
    this.visible = v;
    if (v && !this.raf && this.ready) { this.last = performance.now(); this.loop(); }
  }

  /** p：处于第几幕（可带小数）；local：每一幕自己的停留进度。 */
  setProgress(p: number, local: number[]) { this.goal = p; this.local = local; }

  glyphOf: GlyphOf = (ch) => this.index.get(ch) ?? this.base[0];

  resize() {
    const rect = this.canvas.getBoundingClientRect();
    this.w = Math.max(rect.width, 1);
    this.h = Math.max(rect.height, 1);
    this.canvas.width = Math.round(this.w * this.dpr);
    this.canvas.height = Math.round(this.h * this.dpr);
    this.scenes = this.builders.map((b) => b(this.w, this.h, this.n, this.glyphOf));
  }

  private buildAtlas() {
    const cell = (this.cell = Math.round(34 * this.dpr));
    this.cols = Math.ceil(Math.sqrt(this.glyphs.length));
    const rows = Math.ceil(this.glyphs.length / this.cols);
    this.atlas = COLORS.map((color) => {
      const c = document.createElement("canvas");
      c.width = this.cols * cell;
      c.height = rows * cell;
      const g = c.getContext("2d")!;
      g.font = `500 ${Math.round(cell * 0.78)}px "Noto Serif SC", "Songti SC", "SimSun", serif`;
      g.textAlign = "center";
      g.textBaseline = "middle";
      g.fillStyle = color;
      this.glyphs.forEach((ch, i) => g.fillText(ch, (i % this.cols + 0.5) * cell, (Math.floor(i / this.cols) + 0.54) * cell));
      return c;
    });
  }

  private loop = () => {
    if (!this.visible) { this.raf = 0; return; }
    const now = performance.now();
    const dt = Math.min(now - this.last, 64);
    this.last = now;
    this.time += dt;
    try { this.frame(dt); } catch (e) { console.error(e); }
    this.raf = requestAnimationFrame(this.loop);
  };

  private frame(dt: number) {
    const { ctx, w, h, dpr, scenes, n } = this;
    if (!scenes.length) return;
    // 滚动本身已经平滑，这里再缓一下，避免滚轮一格一格的顿挫。
    this.shown += (this.goal - this.shown) * (this.reduced ? 1 : 1 - Math.pow(0.86, dt / 16));
    const p = clamp(this.shown, 0, scenes.length - 1);
    const i0 = Math.floor(p), i1 = Math.min(i0 + 1, scenes.length - 1), f = p - i0;
    const A = scenes[i0], B = scenes[i1];
    const spring = this.reduced ? 1 : 1 - Math.pow(1 - 0.12, dt / 16);
    const fade = this.reduced ? 1 : 1 - Math.pow(1 - 0.08, dt / 16);
    const ptr = this.pointer;
    const lamp = (A.lamp ? 1 - f : 0) + (B.lamp ? f : 0);
    const R = 150, R2 = R * R;
    const t0 = this.time * 0.00035;

    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);

    const atlas = this.atlas, cell = this.cell, cols = this.cols;
    for (let k = 0; k < n; k++) {
      const d = this.seed[k];
      const t = i0 === i1 ? 0 : smooth(clamp((f - d * 0.3) / 0.7));
      const a = A.targets[k], b = B.targets[k];
      let tx = a.x + (b.x - a.x) * t;
      let ty = a.y + (b.y - a.y) * t;
      // 飞行途中沿垂直方向带一点弧度，像墨在水里散开。
      if (t > 0 && t < 1) {
        const vx = b.x - a.x, vy = b.y - a.y;
        const bend = Math.sin(t * Math.PI) * (d - 0.5) * 0.35;
        tx += -vy * bend;
        ty += vx * bend;
      }
      const drift = this.reduced ? 0 : (A.drift ?? 0) * (1 - t) + (B.drift ?? 0) * t;
      if (drift) {
        tx += Math.sin(t0 * (0.6 + d) + d * 50) * drift;
        ty += Math.cos(t0 * (0.5 + d * 0.8) + d * 30) * drift * 0.7;
      }
      this.x[k] += (tx - this.x[k]) * spring;
      this.y[k] += (ty - this.y[k]) * spring;

      let px = 0, py = 0, glow = 0;
      if (ptr.active && lamp > 0.01) {
        const dx = this.x[k] - ptr.x, dy = this.y[k] - ptr.y, d2 = dx * dx + dy * dy;
        if (d2 < R2) {
          const dist = Math.sqrt(d2) || 1, q = 1 - dist / R;
          px = (dx / dist) * q * q * 46 * lamp;
          py = (dy / dist) * q * q * 46 * lamp;
          glow = q * lamp;
        }
      }
      this.ox[k] += (px - this.ox[k]) * 0.14;
      this.oy[k] += (py - this.oy[k]) * 0.14;

      const targetA = a.a + (b.a - a.a) * t;
      this.al[k] += (targetA - this.al[k]) * fade;
      const alpha = Math.min(this.al[k] + glow * 0.6, 1);
      if (alpha < 0.015) continue;

      const late = t >= 0.5;
      const hold = late ? B : A;
      let color = late ? b.c : a.c;
      const tinted = hold.tint?.(k, this.local[late ? i1 : i0] ?? 0);
      if (tinted !== undefined) color = tinted;
      if (glow > 0.45) color = GOLD;
      const g = (late ? b.g : a.g) ?? this.base[k];
      const s = a.s + (b.s - a.s) * t;
      ctx.globalAlpha = alpha;
      ctx.drawImage(atlas[color], (g % cols) * cell, Math.floor(g / cols) * cell, cell, cell,
        this.x[k] + this.ox[k] - s / 2, this.y[k] + this.oy[k] - s / 2, s, s);
    }
    ctx.globalAlpha = 1;

    // 叠加层（连线、山月、弧线、标签），按两幕的权重交叉淡入淡出。
    const tf = smooth(f);
    const info = (alpha: number, i: number): OverlayInfo => ({ alpha, local: this.local[i] ?? 0, time: this.time, pointer: ptr, w, h });
    if (A.overlay && 1 - tf > 0.01) { ctx.save(); A.overlay(ctx, info(1 - tf, i0)); ctx.restore(); }
    if (i1 !== i0 && B.overlay && tf > 0.01) { ctx.save(); B.overlay(ctx, info(tf, i1)); ctx.restore(); }
  }
}
