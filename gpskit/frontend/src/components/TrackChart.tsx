import type { Point } from '../types';

export interface TrackChartProps {
  points: Point[];
  downsample: boolean;
  serverDownsampled: boolean;
  onToggleDownsample: (value: boolean) => void;
  loading: boolean;
  error: string | null;
}

/** 参考解：点列表来自 /track 的服务端抽稀（1 分钟一桶 + 首尾点），浏览器不再拉全量点自己抽稀。 */
export function TrackChart({
  points,
  downsample,
  serverDownsampled,
  onToggleDownsample,
  loading,
  error,
}: TrackChartProps) {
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
            服务端抽稀：{serverDownsampled ? '已开启' : '已关闭'}；当前显示 {points.length} 个点
          </p>
          <ol className="point-list" aria-label="轨迹点列表">
            {points.slice(0, 500).map((point) => (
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
