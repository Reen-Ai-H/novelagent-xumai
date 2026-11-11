import { useEffect, useMemo, useState, type ReactNode } from "react";
import { hash } from "../lib";
import { useWidth } from "../ui";

/**
 * 夜山：每本书的页头都是一幅只属于它的水墨山水。
 * 中景那道描了金边的山脊不是装饰——它就是全书逐章的张力曲线，月亮悬在最高潮的那一章上空。
 * 远山和近丘由书名播种的噪声生成，所以同一本书每次看到的都是同一座山。
 */
function rng(seed: number) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** 过每个点的平滑曲线（Catmull-Rom → 贝塞尔）。 */
export function smooth(points: (readonly [number, number])[]): string {
  let d = `M${points[0][0].toFixed(1)},${points[0][1].toFixed(1)}`;
  for (let i = 0; i < points.length - 1; i++) {
    const p0 = points[Math.max(i - 1, 0)], p1 = points[i], p2 = points[i + 1], p3 = points[Math.min(i + 2, points.length - 1)];
    d += ` C${(p1[0] + (p2[0] - p0[0]) / 6).toFixed(1)},${(p1[1] + (p2[1] - p0[1]) / 6).toFixed(1)} ${(p2[0] - (p3[0] - p1[0]) / 6).toFixed(1)},${(p2[1] - (p3[1] - p1[1]) / 6).toFixed(1)} ${p2[0].toFixed(1)},${p2[1].toFixed(1)}`;
  }
  return d;
}

const LAYERS = [
  { base: 0.5, amp: 0.3, follow: 0.2, top: "#6b7aa3", opacity: 0.5, delay: 0 },
  { base: 0.63, amp: 0.3, follow: 0.4, top: "#465273", opacity: 0.9, delay: 0.16 },
  { base: 0.84, amp: 0.46, follow: 1, top: "#262e42", opacity: 1, delay: 0.32 }, // 真实的张力山脊
  { base: 0.97, amp: 0.15, follow: 0, top: "#0d0f14", opacity: 1, delay: 0.5 },
];

export function Mountains({ seed, tension, height, caption = true }: {
  seed: string; tension?: number[]; height: number; caption?: boolean;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const scene = useMemo(() => {
    if (!width) return null;
    const random = rng(hash(seed) || 1);
    const hasData = !!tension && tension.some((t) => t > 0);
    const data = hasData ? tension! : [];
    const at = (u: number) => { // 0..1 → 张力 0..1，线性插值
      if (!hasData) return 0.4;
      const pos = Math.min(Math.max(u * data.length - 0.5, 0), data.length - 1);
      const i = Math.floor(pos), f = pos - i;
      return (data[i] * (1 - f) + (data[Math.min(i + 1, data.length - 1)] ?? data[i]) * f) / 100;
    };
    const layers = LAYERS.map((layer, k) => {
      const waves = [1.1, 2.3, 4.9, 9.7].map((f, j) => ({ f: f * (0.8 + random() * 0.5), p: random() * Math.PI * 2, a: 1 / (j + 1) ** 1.25 }));
      const total = waves.reduce((s, w) => s + w.a, 0);
      const steps = k === 2 && hasData ? Math.max(data.length * 2, 24) : 56;
      const shift = (random() - 0.5) * 0.12 * (1 - layer.follow);
      const points = Array.from({ length: steps + 1 }, (_, i) => {
        const u = i / steps;
        const noise = waves.reduce((s, w) => s + Math.sin(u * w.f * Math.PI * 2 + w.p) * w.a, 0) / total / 2 + 0.5;
        const h = layer.follow * at(u + shift) + (1 - layer.follow) * noise;
        return [u * width, (layer.base - layer.amp * h) * height] as const;
      });
      const line = smooth(points);
      return { ...layer, line, fill: `${line} L${width},${height} L0,${height} Z`, points };
    });
    const peak = hasData ? data.indexOf(Math.max(...data)) : -1;
    const ridge = layers[2].points;
    const rawX = peak >= 0 ? ((peak + 0.5) / data.length) * width : width * 0.72;
    const peakX = Math.min(Math.max(rawX, width * 0.08), width * 0.9);
    const peakY = ridge.reduce((best, p) => (Math.abs(p[0] - peakX) < Math.abs(best[0] - peakX) ? p : best), ridge[0])[1];
    const stars = Array.from({ length: Math.round(width / 26) }, () => ({ x: random() * width, y: random() * height * 0.5, r: 0.4 + random() * 1.1, d: random() * 4 }));
    return { layers, moon: { x: peakX, y: Math.max(peakY - height * 0.2, 46) }, peak: peak + 1, stars, hasData };
  }, [seed, tension, width, height]);

  return (
    <div className="mountains" ref={ref} style={{ height }} aria-hidden>
      {scene && (
        <svg width={width} height={height}>
          <defs>
            <radialGradient id="mt-glow" cx="50%" cy="50%" r="50%">
              <stop offset="0" stopColor="#f3cf8a" stopOpacity="0.5" /><stop offset="0.35" stopColor="#e5553b" stopOpacity="0.16" /><stop offset="1" stopColor="#e5553b" stopOpacity="0" />
            </radialGradient>
            {scene.layers.map((l, k) => (
              <linearGradient key={k} id={`mt-${k}`} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0" stopColor={l.top} stopOpacity={l.opacity} /><stop offset="1" stopColor="#0b0c10" stopOpacity={k === 3 ? 1 : 0.35} />
              </linearGradient>
            ))}
            <linearGradient id="mt-ridge" x1="0" y1="0" x2="1" y2="0">
              <stop offset="0" stopColor="#e9c98a" stopOpacity="0.15" /><stop offset="0.5" stopColor="#f3d79c" /><stop offset="1" stopColor="#e9c98a" stopOpacity="0.5" />
            </linearGradient>
          </defs>
          {scene.stars.map((s, i) => <circle key={i} className="mt-star" cx={s.x} cy={s.y} r={s.r} style={{ animationDelay: `${s.d}s` }} />)}
          <g className="mt-moon">
            <circle cx={scene.moon.x} cy={scene.moon.y} r={height * 0.62} fill="url(#mt-glow)" />
            <circle cx={scene.moon.x} cy={scene.moon.y} r={Math.max(height * 0.055, 17)} fill="#f8e7bb" className="mt-disc" />
          </g>
          {scene.layers.map((l, k) => (
            <g key={k} className="mt-layer" style={{ animationDelay: `${l.delay}s` }}>
              <path d={l.fill} fill={`url(#mt-${k})`} />
              {k === 2 && scene.hasData && <path className="mt-ridge" d={l.line} pathLength={1} stroke="url(#mt-ridge)" />}
            </g>
          ))}
        </svg>
      )}
      {caption && scene?.hasData && <div className="mt-caption">金线山脊即全书张力 · 月悬第 {scene.peak} 章</div>}
    </div>
  );
}

/** 数字从 0 滚到目标值，只在首次出现时播放一次。 */
export function CountUp({ value, duration = 1100 }: { value: number; duration?: number }) {
  const [shown, setShown] = useState(0);
  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) { setShown(value); return; }
    let frame = 0;
    const start = performance.now();
    const tick = (now: number) => {
      const t = Math.min((now - start) / duration, 1);
      setShown(Math.round(value * (1 - (1 - t) ** 3)));
      if (t < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [value, duration]);
  return <>{shown.toLocaleString()}</>;
}

export function BookHero({ seed, tension, title, meta, logline, stats, top, compact }: {
  seed: string; tension?: number[]; title: string; meta: ReactNode; logline?: string;
  stats?: [number, string][]; top: ReactNode; compact?: boolean;
}) {
  return (
    <header className={`bhero ${compact ? "compact" : ""}`}>
      <Mountains seed={seed} tension={tension} height={compact ? 300 : 520} />
      <div className="bhero-shade" />
      <div className="page bhero-inner">
        <div className="bhero-top">{top}</div>
        <div className="bhero-text">
          <h1>{[...title].map((ch, i) => <span key={i} style={{ animationDelay: `${0.25 + i * 0.045}s` }}>{ch}</span>)}</h1>
          <div className="bhero-meta">{meta}</div>
          {logline && <p className="bhero-logline">{logline}</p>}
        </div>
        {stats && (
          <div className="bhero-stats">
            {stats.map(([n, label], i) => (
              <div key={label} style={{ animationDelay: `${0.9 + i * 0.07}s` }}><b><CountUp value={n} /></b><span>{label}</span></div>
            ))}
          </div>
        )}
      </div>
    </header>
  );
}
