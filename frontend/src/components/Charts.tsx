import type { DimensionMetric, EvalRunInfo } from '../types';

export function TrendChart({ runs }: { runs: EvalRunInfo[] }) {
  const pts = runs.length
    ? runs
    : [{ seq: 1, summary: { pass_rate: 0, avg_latency_ms: 0 } } as EvalRunInfo];
  const W = 520;
  const H = 164;
  const padL = 38;
  const padR = 44;
  const padT = 16;
  const padB = 26;
  const innerW = W - padL - padR;
  const innerH = H - padT - padB;
  const stepX = pts.length > 1 ? innerW / (pts.length - 1) : 0;

  // Dynamic latency axis ceiling (never hard-capped at 5000ms without labels!)
  const maxLatMs = Math.max(2000, ...pts.map((r) => Number(r.summary?.avg_latency_ms || 0) * 1.15));
  const yPass = (v: number) => padT + innerH - (Math.max(0, Math.min(100, v)) / 100) * innerH;
  const yLat = (ms: number) => padT + innerH - (Math.min(maxLatMs, Math.max(0, ms)) / maxLatMs) * innerH;
  const xAt = (i: number) => (pts.length > 1 ? padL + i * stepX : padL + innerW / 2);

  const passPts = pts.map((r, i) => `${xAt(i).toFixed(1)},${yPass(r.summary?.pass_rate || 0).toFixed(1)}`).join(' ');
  const latPts = pts.map((r, i) => `${xAt(i).toFixed(1)},${yLat(r.summary?.avg_latency_ms || 0).toFixed(1)}`).join(' ');
  const y90 = yPass(90);

  return (
    <svg viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', height: 'auto', display: 'block' }}>
      {[0, 50, 100].map((v) => {
        const y = yPass(v);
        const latTickSec = ((v / 100) * (maxLatMs / 1000)).toFixed(1);
        return (
          <g key={v}>
            <line x1={padL} y1={y} x2={W - padR} y2={y} stroke="var(--border-soft)" />
            <text x={padL - 8} y={y + 3.5} textAnchor="end" fill="var(--ink-muted)" fontSize="10" className="mono">
              {v}%
            </text>
            <text x={W - padR + 6} y={y + 3.5} textAnchor="start" fill="var(--mineral-teal)" fontSize="9.5" className="mono">
              {latTickSec}s
            </text>
          </g>
        );
      })}
      <line x1={padL} y1={y90} x2={W - padR} y2={y90} stroke="var(--rose)" strokeOpacity="0.45" strokeDasharray="4 4" />
      {pts.length > 1 && (
        <>
          <polyline className="trend-line" fill="none" stroke="var(--slate-indigo)" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" points={passPts} />
          <polyline className="trend-line" fill="none" stroke="var(--mineral-teal)" strokeWidth="1.8" strokeDasharray="4 4" strokeLinecap="round" strokeLinejoin="round" points={latPts} />
        </>
      )}
      {pts.map((r, i) => {
        const cx = xAt(i);
        const cy = yPass(r.summary?.pass_rate || 0);
        return (
          <g key={r.id || i}>
            <circle cx={cx} cy={cy} r="3.8" fill="var(--bg-card)" stroke="var(--slate-indigo)" strokeWidth="2" />
            <text x={cx} y={H - 6} textAnchor="middle" fill="var(--ink-muted)" fontSize="10.5" className="mono">
              #{String(r.seq || i + 1).padStart(2, '0')}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

export function DimensionBarChart({
  dims,
  metric,
}: {
  dims: DimensionMetric[];
  metric: 'pass' | 'latency' | 'tokens';
}) {
  // Show ALL evaluated dimensions dynamically (no silent slice(0, 4) truncation!)
  const list = dims.length ? dims : [{ dimension: '综合维度', pass_rate: 0, avg_latency_ms: 0, avg_tokens: 0 }];
  const W = Math.max(520, list.length * 105 + 80);
  const H = 258;
  const padL = 44;
  const padR = 36;
  const padT = 26;
  const padB = 38;
  const chartH = H - padT - padB;
  const groupW = (W - padL - padR) / list.length;

  const isPass = metric === 'pass';
  const isLat = metric === 'latency';
  const dynamicLatMax = Math.max(3.0, Math.ceil(Math.max(...list.map((d) => (d.avg_latency_ms || 0) / 1000)) * 1.2 * 2) / 2);
  const maxVal = isPass ? 100 : isLat ? dynamicLatMax : Math.max(1000, ...list.map((d) => (d.avg_tokens || 0) * 1.15));
  const ticks = isPass
    ? [0, 50, 100]
    : isLat
      ? [0, Number((maxVal / 3).toFixed(1)), Number(((maxVal * 2) / 3).toFixed(1)), Number(maxVal.toFixed(1))]
      : [0, Math.round(maxVal / 3), Math.round((maxVal * 2) / 3), Math.round(maxVal)];
  const yPos = (v: number) => padT + chartH - (Math.min(v, maxVal) / Math.max(1, maxVal)) * chartH;
  const fmt = (v: number) => (isPass ? `${Math.round(v)}%` : isLat ? `${v.toFixed(1)}s` : `${Math.round(v)}`);
  const y90 = yPos(90);

  return (
    <div style={{ overflowX: 'auto' }}>
      <svg viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', minWidth: Math.min(W, 520), height: 'auto', display: 'block' }}>
        {ticks.map((v, idx) => {
          const y = yPos(v);
          return (
            <g key={`${v}-${idx}`}>
              <line x1={padL} y1={y} x2={W - padR} y2={y} stroke="var(--border-soft)" />
              <text x={padL - 8} y={y + 3.5} textAnchor="end" fill="var(--ink-muted)" fontSize="10" className="mono">
                {fmt(v)}
              </text>
            </g>
          );
        })}
        {isPass && (
          <>
            <line x1={padL} y1={y90} x2={W - padR} y2={y90} stroke="var(--rose)" strokeOpacity="0.45" strokeDasharray="4 4" />
            <text x={W - padR + 5} y={y90 + 3.5} textAnchor="start" fill="var(--rose)" fontSize="9.5" className="mono">
              90%
            </text>
          </>
        )}
        {list.map((m, i) => {
          const val = isPass ? Number(m.pass_rate || 0) : isLat ? Number(m.avg_latency_ms || 0) / 1000 : Number(m.avg_tokens || 0);
          const cx = padL + i * groupW + groupW / 2;
          const barW = Math.min(46, Math.max(22, groupW * 0.45));
          const x = cx - barW / 2;
          const y = yPos(val);
          const h = Math.max(4, padT + chartH - y);
          const fill = isPass && val < 90 ? 'var(--rose)' : 'var(--slate-indigo)';
          return (
            <g key={m.dimension}>
              <rect className="bar-anim" x={x} y={y} width={barW} height={h} rx="7" fill={fill} />
              <text x={cx} y={y - 7} textAnchor="middle" fill={fill} fontSize="11.5" fontWeight="650" className="mono">
                {fmt(val)}
              </text>
              <text x={cx} y={H - 12} textAnchor="middle" fill="var(--ink-primary)" fontSize="11.5" fontWeight="550">
                {m.dimension.length > 8 ? `${m.dimension.slice(0, 8)}…` : m.dimension}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}
