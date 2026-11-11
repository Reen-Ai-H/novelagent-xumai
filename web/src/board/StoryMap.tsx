import { useMemo, useState } from "react";
import type { StoryEvent } from "../api";
import { BEAT_LABEL, charColor } from "../lib";
import { useBoard, useWidth } from "../ui";

/**
 * 故事脉络图：整本书压在一张图上。横轴是章节，从上到下依次是
 * 结构分段 → 张力曲线 → 剧情线与事件 → 伏笔的埋与收 → 人物出场。
 * 所有图层共用同一条章节轴，所以竖着看一列就是「这一章发生了什么」。
 */
const GUTTER = 136;
const PAD_R = 20;
const ACT_H = 30;
const TENSION_H = 76;
const LANE_H = 34;
const FORE_H = 24;
const CAST_H = 20;
const GAP = 26;
const MAX_CAST = 8;

export function StoryMap() {
  const { board, idx, open, read } = useBoard();
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const [focus, setFocus] = useState<string | null>(null); // 高亮的剧情线

  const n = board.chapters.length;
  const layout = useMemo(() => {
    const inner = Math.max(width - GUTTER - PAD_R, 200);
    const col = inner / Math.max(n, 1);
    const x = (ch: number) => GUTTER + (ch - 0.5) * col;
    const lanes = board.plotlines.map((p) => ({
      line: p,
      events: board.events.filter((e) => e.plotlines.includes(p.id)).sort((a, b) => a.chapter - b.chapter),
    }));
    const loose = board.events.filter((e) => !e.plotlines.some((id) => idx.lineColor.has(id)));
    const cast = idx.cast.slice(0, MAX_CAST);
    let y = 0;
    const yActs = y; y += ACT_H + GAP;
    const yTension = y; y += TENSION_H + GAP;
    const yLanes = y; y += (lanes.length + (loose.length ? 1 : 0)) * LANE_H + GAP;
    const yFore = y; y += board.foreshadowings.length * FORE_H + (board.foreshadowings.length ? GAP : 0);
    const yCast = y; y += cast.length * CAST_H + 8;
    const yAxis = y; y += 22;
    return { col, x, lanes, loose, cast, yActs, yTension, yLanes, yFore, yCast, yAxis, height: y };
  }, [board, idx, width, n]);

  if (!n) return null;
  const { col, x, lanes, loose, cast } = layout;
  const tick = Math.max(1, Math.ceil(n / Math.max(Math.floor((width - GUTTER) / 46), 1)));

  // 张力曲线：Catmull-Rom 转贝塞尔，保证过每个数据点。
  const pts = board.chapters.map((c) => [x(c.index), layout.yTension + TENSION_H - (c.tension / 100) * TENSION_H] as const);
  let curve = `M${pts[0][0]},${pts[0][1]}`;
  for (let i = 0; i < pts.length - 1; i++) {
    const p0 = pts[Math.max(i - 1, 0)], p1 = pts[i], p2 = pts[i + 1], p3 = pts[Math.min(i + 2, pts.length - 1)];
    curve += ` C${p1[0] + (p2[0] - p0[0]) / 6},${p1[1] + (p2[1] - p0[1]) / 6} ${p2[0] - (p3[0] - p1[0]) / 6},${p2[1] - (p3[1] - p1[1]) / 6} ${p2[0]},${p2[1]}`;
  }
  const base = layout.yTension + TENSION_H;
  const area = `${curve} L${pts[pts.length - 1][0]},${base} L${pts[0][0]},${base} Z`;

  // 同一条线上同一章的多个事件横向错开。
  const spread = (events: StoryEvent[], e: StoryEvent) => {
    const same = events.filter((o) => o.chapter === e.chapter);
    if (same.length < 2) return 0;
    const step = Math.min(14, (col * 0.7) / same.length);
    return (same.indexOf(e) - (same.length - 1) / 2) * step;
  };

  const hovered = hover ? board.chapters[hover - 1] : null;
  const hoveredEvents = hover ? board.events.filter((e) => e.chapter === hover) : [];
  const tipLeft = hover ? Math.min(Math.max(x(hover) - 150, GUTTER), Math.max(width - 316, GUTTER)) : 0;

  return (
    <div className="storymap" ref={ref}>
      {width > 0 && (
        <svg
          width={width}
          height={layout.height}
          onMouseLeave={() => setHover(null)}
          onMouseMove={(e) => {
            const rect = e.currentTarget.getBoundingClientRect();
            const ch = Math.floor((e.clientX - rect.left - GUTTER) / col) + 1;
            setHover(ch >= 1 && ch <= n ? ch : null);
          }}
          onClick={() => hover && read(hover)}
        >
          <defs>
            <linearGradient id="sm-heat" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" stopColor="#e3bf7c" stopOpacity="0.42" /><stop offset="1" stopColor="#e5553b" stopOpacity="0" />
            </linearGradient>
          </defs>
          {hover && <rect className="sm-col" x={x(hover) - col / 2} y={0} width={col} height={layout.height - 22} rx={4} />}

          {/* 结构分段 */}
          <text className="sm-group" x={0} y={layout.yActs + 19}>结构</text>
          {board.overview.acts.map((act, i) => {
            const x0 = x(act.start) - col / 2, w = (act.end - act.start + 1) * col;
            return (
              <g key={i}>
                <rect className="sm-act" x={x0 + 1} y={layout.yActs} width={Math.max(w - 2, 2)} height={ACT_H} rx={3} />
                {w > 40 && (
                  <text className="sm-act-label" x={x0 + w / 2} y={layout.yActs + 19} textAnchor="middle">
                    {act.title.length * 13 < w - 8 ? act.title : act.title.slice(0, Math.max(Math.floor((w - 8) / 13), 1))}
                  </text>
                )}
                <title>{`${act.title}（第 ${act.start}–${act.end} 章）\n${act.summary}`}</title>
              </g>
            );
          })}

          {/* 张力 */}
          <text className="sm-group" x={0} y={layout.yTension + 14}>张力</text>
          <line className="sm-base" x1={GUTTER} x2={width - PAD_R} y1={base} y2={base} />
          <path className="sm-area" d={area} />
          <path className="sm-curve" d={curve} pathLength={1} />
          {hover && <circle className="sm-tension-dot" cx={pts[hover - 1][0]} cy={pts[hover - 1][1]} r={4} />}

          {/* 剧情线 */}
          <text className="sm-group" x={0} y={layout.yLanes - 8}>剧情线</text>
          {lanes.map(({ line, events }, i) => {
            const y = layout.yLanes + i * LANE_H + LANE_H / 2;
            const color = idx.lineColor.get(line.id)!;
            const dim = focus && focus !== line.id;
            return (
              <g key={line.id} opacity={dim ? 0.18 : 1}>
                <text
                  className="sm-label link" x={GUTTER - 14} y={y + 4} textAnchor="end"
                  onMouseEnter={() => setFocus(line.id)} onMouseLeave={() => setFocus(null)}
                  onClick={(e) => { e.stopPropagation(); open(line); }}
                >
                  {line.title.length > 8 ? line.title.slice(0, 7) + "…" : line.title}
                </text>
                <line className="sm-rail" x1={GUTTER} x2={width - PAD_R} y1={y} y2={y} />
                {events.length > 0 && (
                  <line
                    className={line.type === "hidden" ? "sm-line" : "sm-line draw"} pathLength={line.type === "hidden" ? undefined : 1}
                    x1={x(events[0].chapter)} x2={x(events[events.length - 1].chapter)} y1={y} y2={y}
                    stroke={color} strokeWidth={line.type === "main" ? 3 : 2} style={{ color, animationDelay: `${0.2 + i * 0.12}s` }}
                    strokeDasharray={line.type === "hidden" ? "2 5" : undefined} strokeLinecap="round"
                  />
                )}
                {events.map((e) => (
                  <circle
                    key={e.id} className="sm-dot pop" cx={x(e.chapter) + spread(events, e)} cy={y} r={2.5 + e.weight * 1.3}
                    fill={e.beat === "climax" || e.beat === "turn" ? color : "var(--surface)"} stroke={color}
                    style={{ color, animationDelay: `${0.3 + i * 0.12 + (e.chapter / n) * 0.9}s` }}
                    onClick={(ev) => { ev.stopPropagation(); open(e); }}
                  >
                    <title>{`第 ${e.chapter} 章 · ${BEAT_LABEL[e.beat]}\n${e.title}`}</title>
                  </circle>
                ))}
              </g>
            );
          })}
          {loose.length > 0 && (
            <g opacity={focus ? 0.18 : 1}>
              <text className="sm-label muted" x={GUTTER - 14} y={layout.yLanes + lanes.length * LANE_H + LANE_H / 2 + 4} textAnchor="end">未归线事件</text>
              {loose.map((e) => (
                <circle
                  key={e.id} className="sm-dot" cx={x(e.chapter) + spread(loose, e)}
                  cy={layout.yLanes + lanes.length * LANE_H + LANE_H / 2} r={2.5 + e.weight * 1.3}
                  fill="var(--surface)" stroke="var(--ink-3)"
                  onClick={(ev) => { ev.stopPropagation(); open(e); }}
                ><title>{`第 ${e.chapter} 章\n${e.title}`}</title></circle>
              ))}
            </g>
          )}

          {/* 伏笔：空心菱形是埋下，实心圆是回收；没收完的拖一条虚线到书末 */}
          {board.foreshadowings.length > 0 && <text className="sm-group" x={0} y={layout.yFore - 8}>伏笔</text>}
          {board.foreshadowings.map((f, i) => {
            const y = layout.yFore + i * FORE_H + FORE_H / 2;
            const px = x(f.plant.chapter);
            const last = f.payoffs.length ? Math.max(...f.payoffs.map((p) => p.chapter)) : f.plant.chapter;
            return (
              <g key={f.id} opacity={focus ? 0.18 : 1}>
                <text className="sm-label link" x={GUTTER - 14} y={y + 4} textAnchor="end" onClick={(e) => { e.stopPropagation(); open(f); }}>
                  {f.title.length > 8 ? f.title.slice(0, 7) + "…" : f.title}
                </text>
                {last > f.plant.chapter && <line className="sm-fore" x1={px} x2={x(last)} y1={y} y2={y} />}
                {f.status !== "resolved" && <line className="sm-fore open" x1={x(last)} x2={width - PAD_R} y1={y} y2={y} />}
                <rect className="sm-plant" x={px - 4.5} y={y - 4.5} width={9} height={9} transform={`rotate(45 ${px} ${y})`}>
                  <title>{`第 ${f.plant.chapter} 章埋下\n${f.plant.detail}`}</title>
                </rect>
                {f.payoffs.map((p, k) => (
                  <circle key={k} className="sm-payoff" cx={x(p.chapter) + (p.chapter === f.plant.chapter ? 12 : 0)} cy={y} r={4.5}>
                    <title>{`第 ${p.chapter} 章回收\n${p.detail}`}</title>
                  </circle>
                ))}
              </g>
            );
          })}

          {/* 人物出场 */}
          <text className="sm-group" x={0} y={layout.yCast - 8}>人物出场</text>
          {cast.map((c, i) => {
            const y = layout.yCast + i * CAST_H;
            const color = charColor(c.name, c.role);
            return (
              <g key={c.id} opacity={focus ? 0.18 : 1}>
                <text className="sm-label link" x={GUTTER - 14} y={y + 14} textAnchor="end" onClick={(e) => { e.stopPropagation(); open(c); }}>{c.name}</text>
                {c.chapters.filter((ch) => ch <= n).map((ch) => (
                  <rect key={ch} x={x(ch) - col / 2 + 1.5} y={y + 4} width={Math.max(col - 3, 1.5)} height={CAST_H - 8} rx={3} fill={color} opacity={0.78} />
                ))}
              </g>
            );
          })}

          {/* 章节轴 */}
          {board.chapters.filter((c) => c.index === 1 || c.index % tick === 0).map((c) => (
            <text key={c.index} className={`sm-tick ${hover === c.index ? "on" : ""}`} x={x(c.index)} y={layout.yAxis + 16} textAnchor="middle">{c.index}</text>
          ))}
        </svg>
      )}
      {hovered && (
        <div className="sm-tip" style={{ left: tipLeft, top: layout.yTension + TENSION_H + 10 }}>
          <div className="sm-tip-head"><b>第 {hovered.index} 章</b><span>张力 {hovered.tension}</span></div>
          <div className="sm-tip-title">{hovered.title}</div>
          {hovered.summary && <p>{hovered.summary}</p>}
          {hoveredEvents.length > 0 && (
            <ul>{hoveredEvents.map((e) => <li key={e.id}><i style={{ background: idx.lineColor.get(e.plotlines[0]) ?? "var(--ink-3)" }} />{e.title}</li>)}</ul>
          )}
        </div>
      )}
    </div>
  );
}
