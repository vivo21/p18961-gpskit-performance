import { useMemo } from 'react';
import type { Point } from '../types';

/** 初始实现：把接口返回的全部点拿到浏览器里，再按 1 分钟抽稀。 */
export function downsampleClient(points: Point[], startTs: string, endTs: string): Point[] {
  if (points.length <= 2) return points;
  const startMs = Date.parse(startTs);
  const endMs = Date.parse(endTs);
  const buckets = Math.max(0, Math.floor((endMs - startMs) / 60000));
  if (buckets === 0) return [points[0], points[points.length - 1]];
  const best = new Map<number, Point>();
  for (const point of points) {
    const offset = (Date.parse(point.ts) - startMs) / 1000;
    if (offset < 0 || offset >= buckets * 60) continue;
    const index = Math.floor(offset / 60);
    const current = best.get(index);
    if (!current || point.speed_kmh > current.speed_kmh) best.set(index, point);
  }
  const middle = [...best.entries()].sort((a, b) => a[0] - b[0]).map((entry) => entry[1]);
  const result: Point[] = [points[0]];
  for (const point of middle) {
    if (result[result.length - 1].id !== point.id) result.push(point);
  }
  if (result[result.length - 1].id !== points[points.length - 1].id) result.push(points[points.length - 1]);
  return result;
}

export interface TrackChartProps {
  points: Point[];
  start: string;
  end: string;
  downsample: boolean;
  onToggleDownsample: (value: boolean) => void;
  loading: boolean;
  error: string | null;
}

export function TrackChart({ points, start, end, downsample, onToggleDownsample, loading, error }: TrackChartProps) {
  const shown = useMemo(
    () => (downsample ? downsampleClient(points, start, end) : points),
    [points, start, end, downsample],
  );
  return (
    <section aria-label="轨迹视图" className="panel">
      <div className="panel-head">
        <h2>轨迹视图</h2>
        <label className="inline-check">
          <input
            type="checkbox"
            checked={downsample}
            onChange={(event) => onToggleDownsample(event.target.checked)}
          />
          每分钟抽稀
        </label>
      </div>
      {error && <p role="alert">加载轨迹失败：{error}</p>}
      {loading && <p role="status">正在加载轨迹……</p>}
      {!loading && !error && (
        <>
          <p className="muted">
            接口返回 {points.length} 个点，当前显示 {shown.length} 个点
          </p>
          <ol className="point-list" aria-label="轨迹点列表">
            {shown.slice(0, 300).map((point) => (
              <li key={point.id}>
                {point.ts} · {point.lat.toFixed(5)}, {point.lon.toFixed(5)} · {point.speed_kmh.toFixed(1)} 千米/时
              </li>
            ))}
          </ol>
        </>
      )}
    </section>
  );
}
