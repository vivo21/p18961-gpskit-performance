import { useExport } from '../features/export/useExport';

export function ExportPanel({ vehicleId }: { vehicleId: number | null }) {
  const { busy, error, message, download } = useExport(vehicleId);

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
