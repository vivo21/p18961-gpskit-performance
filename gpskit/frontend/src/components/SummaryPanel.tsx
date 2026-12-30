import { useCallback, useEffect, useState } from 'react';
import { api } from '../api';
import type { SummaryResponse } from '../types';

function formatMinutes(seconds: number): string {
  const minutes = Math.floor(seconds / 60);
  const rest = seconds % 60;
  return `${minutes} 分 ${rest} 秒`;
}

export function SummaryPanel({ vehicleId }: { vehicleId: number | null }) {
  const [summary, setSummary] = useState<SummaryResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const load = useCallback(() => {
    if (!vehicleId) {
      setSummary(null);
      return;
    }
    setLoading(true);
    setError(null);
    api
      .summary(vehicleId)
      .then(setSummary)
      .catch((exc: unknown) => setError(exc instanceof Error ? exc.message : '加载汇总失败'))
      .finally(() => setLoading(false));
  }, [vehicleId]);

  useEffect(load, [load]);

  const recompute = async () => {
    if (!vehicleId || !summary) return;
    setMessage(null);
    setError(null);
    try {
      const result = await api.recompute(vehicleId, summary.from_date, summary.to_date);
      setMessage(`已重算 ${result.rows} 天`);
      load();
    } catch (exc: unknown) {
      setError(exc instanceof Error ? exc.message : '重算失败');
    }
  };

  return (
    <section aria-label="日汇总" className="panel">
      <div className="panel-head">
        <h2>日汇总</h2>
        <button type="button" onClick={recompute} disabled={!vehicleId || !summary || loading}>
          重算所选车辆汇总
        </button>
      </div>
      {message && <p role="status">{message}</p>}
      {error && <p role="alert">{error}</p>}
      {loading && <p role="status">正在加载汇总……</p>}
      {!loading && summary && summary.days.length === 0 && <p role="status">暂无汇总数据</p>}
      {summary && summary.days.length > 0 && (
        <table aria-label="按日汇总表">
          <thead>
            <tr>
              <th>日期</th>
              <th>里程（千米）</th>
              <th>停留时长</th>
              <th>超速次数</th>
              <th>点数</th>
              <th>最高速度（千米/时）</th>
            </tr>
          </thead>
          <tbody>
            {summary.days.map((day) => (
              <tr key={day.stat_date}>
                <td>{day.stat_date}</td>
                <td>{day.distance_km.toFixed(3)}</td>
                <td>{formatMinutes(day.stop_seconds)}</td>
                <td>{day.overspeed_count}</td>
                <td>{day.point_count}</td>
                <td>{day.max_speed_kmh === null ? '—' : day.max_speed_kmh.toFixed(1)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {summary && <p className="muted">汇总区间：{summary.from_date} 至 {summary.to_date}</p>}
    </section>
  );
}
