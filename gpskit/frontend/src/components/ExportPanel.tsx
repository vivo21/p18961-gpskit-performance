import { useState } from 'react';
import { api, apiKey } from '../api';

function windowIso(hours: number): { start: string; end: string } {
  const end = new Date();
  const start = new Date(end.getTime() - hours * 3600 * 1000);
  return { start: start.toISOString(), end: end.toISOString() };
}

export function ExportPanel({ vehicleId }: { vehicleId: number | null }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const download = async (hours: number) => {
    if (!vehicleId) return;
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const { start, end } = windowIso(hours);
      const response = await fetch(api.exportUrl(vehicleId, start, end), {
        headers: { 'X-API-Key': apiKey() },
      });
      if (!response.ok) {
        throw new Error(`导出失败（${response.status}）`);
      }
      // 初始实现：等整个响应读完再一次性生成 Blob。
      const blob = await response.blob();
      const link = document.createElement('a');
      link.href = URL.createObjectURL(blob);
      link.download = `trajectory-${vehicleId}.ndjson`;
      link.click();
      URL.revokeObjectURL(link.href);
      setMessage(`已导出 ${blob.size} 字节`);
    } catch (exc: unknown) {
      setError(exc instanceof Error ? exc.message : '导出失败');
    } finally {
      setBusy(false);
    }
  };

  return (
    <section aria-label="导出" className="panel">
      <h2>轨迹导出</h2>
      <div className="row">
        <button type="button" disabled={!vehicleId || busy} onClick={() => download(24)}>
          导出最近 24 小时
        </button>
        <button type="button" disabled={!vehicleId || busy} onClick={() => download(24 * 7)}>
          导出最近 7 天
        </button>
      </div>
      {message && <p role="status">{message}</p>}
      {error && <p role="alert">{error}</p>}
    </section>
  );
}
