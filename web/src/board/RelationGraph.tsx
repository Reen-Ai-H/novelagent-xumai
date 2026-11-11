import { forceCenter, forceCollide, forceLink, forceManyBody, forceSimulation, forceX, forceY } from "d3-force";
import { useMemo, useState } from "react";
import type { Character } from "../api";
import { RELATION_COLOR, RELATION_LABEL, charColor } from "../lib";
import { Seal, useBoard, useWidth } from "../ui";

interface Node { id: string; c: Character; r: number; x: number; y: number }

/** 人物关系图。布局一次算完（不抖动），点人物看他的所有关系，点连线编辑关系。 */
export function RelationGraph({ height = 560, compact = false }: { height?: number; compact?: boolean }) {
  const { board, idx, open, create } = useBoard();
  const [ref, width] = useWidth<HTMLDivElement>();
  const [picked, setPicked] = useState<string | null>(null);
  const [hover, setHover] = useState<string | null>(null);

  const graph = useMemo(() => {
    if (!width) return null;
    const linked = new Set(board.relationships.flatMap((r) => [r.source, r.target]));
    const nodes: Node[] = idx.cast
      .filter((c) => linked.has(c.id) || c.importance >= 50)
      .map((c) => ({ id: c.id, c, r: 15 + (c.importance / 100) * 17, x: 0, y: 0 }));
    const ids = new Set(nodes.map((n) => n.id));
    const links = board.relationships
      .filter((r) => ids.has(r.source) && ids.has(r.target))
      .map((r) => ({ source: r.source, target: r.target, rel: r }));
    // 连线长度随画布面积伸缩，让图铺满而不是挤在中间。
    const reach = Math.max(90, Math.min(230, Math.sqrt((width * height) / Math.max(nodes.length, 1)) * 0.95));
    const sim = forceSimulation(nodes as never[])
      .force("link", forceLink(links as never[]).id((d: unknown) => (d as Node).id).distance((l: unknown) => reach * (1.25 - (l as typeof links[number]).rel.strength * 0.1)).strength(0.45))
      .force("charge", forceManyBody().strength(-reach * 5.5))
      .force("collide", forceCollide().radius((d: unknown) => (d as Node).r + 26))
      .force("center", forceCenter(width / 2, height / 2))
      .force("x", forceX(width / 2).strength(0.035 * (height / width) + 0.01))
      .force("y", forceY(height / 2).strength(0.09))
      .stop();
    for (let i = 0; i < 320; i++) sim.tick();
    for (const node of nodes) {
      node.x = Math.max(node.r + 30, Math.min(width - node.r - 30, node.x));
      node.y = Math.max(node.r + 12, Math.min(height - node.r - 26, node.y));
    }
    const pos = new Map(nodes.map((n) => [n.id, n]));
    return { nodes, pos, links: links.map((l) => l.rel) };
  }, [board.relationships, idx.cast, width, height]);

  const active = hover ?? picked;
  const near = useMemo(() => {
    if (!active) return null;
    const set = new Set([active]);
    for (const r of board.relationships) {
      if (r.source === active) set.add(r.target);
      if (r.target === active) set.add(r.source);
    }
    return set;
  }, [active, board.relationships]);
  const pickedChar = picked ? idx.byId.get(picked) : null;
  const pickedRels = picked ? board.relationships.filter((r) => r.source === picked || r.target === picked) : [];

  return (
    <div className={`relgraph ${compact ? "compact" : ""}`}>
      <div className="relgraph-canvas" ref={ref} style={{ height }}>
        {graph && (
          <svg width={width} height={height} onClick={() => setPicked(null)}>
            {graph.links.map((r) => {
              const a = graph.pos.get(r.source)!, b = graph.pos.get(r.target)!;
              const on = !near || (near.has(r.source) && near.has(r.target) && (r.source === active || r.target === active));
              const mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2;
              return (
                <g key={r.id} opacity={on ? 1 : 0.08} className="rg-link" onClick={(e) => { e.stopPropagation(); open(r); }}>
                  <line x1={a.x} y1={a.y} x2={b.x} y2={b.y} stroke="transparent" strokeWidth={14} />
                  <line
                    x1={a.x} y1={a.y} x2={b.x} y2={b.y} stroke={RELATION_COLOR[r.category]}
                    strokeWidth={0.6 + r.strength * 0.55} strokeDasharray={r.category === "rival" || r.category === "enemy" ? "5 4" : undefined}
                  />
                  {near && on && r.label && (
                    <g>
                      <rect className="rg-label-bg" x={mx - r.label.length * 6.2 - 6} y={my - 10} width={r.label.length * 12.4 + 12} height={20} rx={10} />
                      <text className="rg-label" x={mx} y={my + 4} textAnchor="middle">{r.label}</text>
                    </g>
                  )}
                </g>
              );
            })}
            {graph.nodes.map((node) => {
              const color = charColor(node.c.name, node.c.role);
              const on = !near || near.has(node.id);
              return (
                <g
                  key={node.id} className="rg-node" transform={`translate(${node.x},${node.y})`} opacity={on ? 1 : 0.15}
                  onMouseEnter={() => setHover(node.id)} onMouseLeave={() => setHover(null)}
                  onClick={(e) => { e.stopPropagation(); setPicked(node.id === picked ? null : node.id); }}
                  onDoubleClick={() => open(node.c)}
                >
                  <circle className="rg-halo" r={node.r + 9} fill={color} style={{ animationDelay: `${(node.x % 7) * 0.4}s` }} />
                  <circle r={node.r} fill="var(--surface)" stroke={color} strokeWidth={node.id === picked ? 3.5 : 1.8} style={{ color }} className="rg-disc" />
                  <text className="rg-char" y={node.r * 0.26} textAnchor="middle" fontSize={node.r * 0.82} fill={color}>
                    {idx.glyph.get(node.c.name)}
                  </text>
                  <text className="rg-name" y={node.r + 16} textAnchor="middle">{node.c.name}</text>
                </g>
              );
            })}
          </svg>
        )}
        <div className="rg-legend">
          {(Object.keys(RELATION_LABEL) as (keyof typeof RELATION_LABEL)[])
            .filter((k) => board.relationships.some((r) => r.category === k))
            .map((k) => <span key={k}><i style={{ background: RELATION_COLOR[k] }} />{RELATION_LABEL[k]}</span>)}
        </div>
      </div>
      {!compact && (
        <aside className="relgraph-side">
          {pickedChar ? (
            <>
              <button className="rs-head" onClick={() => open(pickedChar)}>
                <Seal name={pickedChar.name} role={pickedChar.role} size={40} />
                <span><b>{pickedChar.name}</b><small>{pickedChar.identity}</small></span>
              </button>
              <div className="rs-count">{pickedRels.length} 段关系</div>
              {pickedRels.map((r) => {
                const other = r.source === picked ? r.target : r.source;
                return (
                  <button key={r.id} className="rs-item" onClick={() => open(r)}>
                    <i style={{ background: RELATION_COLOR[r.category] }} />
                    <span><b>{idx.name(other)}</b><em>{r.label || RELATION_LABEL[r.category]}</em><small>{r.description}</small></span>
                  </button>
                );
              })}
              <button className="btn ghost sm" onClick={() => create("relationship", { source: picked })}>＋ 为 {pickedChar.name} 添加关系</button>
            </>
          ) : (
            <div className="rs-hint">
              <b>怎么看这张图</b>
              <p>圆越大，人物越重要；线越粗，关系越紧密；虚线表示较量或敌对。</p>
              <p>点一个人物，只看与 Ta 有关的人；点连线可以修改这段关系；双击人物打开人物卡。</p>
              <button className="btn ghost sm" onClick={() => create("relationship")}>＋ 添加关系</button>
            </div>
          )}
        </aside>
      )}
    </div>
  );
}
