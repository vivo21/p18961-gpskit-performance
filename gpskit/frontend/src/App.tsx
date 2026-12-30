import { useEffect, useMemo, useState } from 'react';
import { ExportPanel } from './components/ExportPanel';
import { SummaryPanel } from './components/SummaryPanel';
import { TrackChart } from './components/TrackChart';
import { VehicleTable } from './components/VehicleTable';
import { useTrack } from './features/track/useTrack';
import { useVehicles } from './hooks/useVehicles';

export default function App() {
  const { vehicles, total, loading, error, reload } = useVehicles();
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [trackStart, setTrackStart] = useState('');
  const [trackEnd, setTrackEnd] = useState('');
  const [downsample, setDownsample] = useState(true);

  useEffect(() => {
    if (!selectedId) {
      setTrackStart('');
      setTrackEnd('');
      return;
    }
    const end = new Date();
    const start = new Date(end.getTime() - 24 * 3600 * 1000);
    setTrackStart(start.toISOString());
    setTrackEnd(end.toISOString());
  }, [selectedId]);

  const {
    points,
    loading: trackLoading,
    error: trackError,
    serverDownsampled,
  } = useTrack(selectedId, trackStart, trackEnd, downsample);

  const selected = useMemo(
    () => vehicles.find((vehicle) => vehicle.id === selectedId) ?? null,
    [vehicles, selectedId],
  );

  return (
    <main className="app">
      <header>
        <h1>gpskit 车队轨迹台</h1>
        <p className="muted">
          共 {total} 辆车，当前显示 {vehicles.length} 辆；选择一辆车查看轨迹、日汇总与导出。
        </p>
      </header>

      <section aria-label="车辆列表区" className="panel">
        <div className="panel-head">
          <h2>车辆</h2>
          <button type="button" onClick={reload} disabled={loading}>
            刷新
          </button>
        </div>
        {loading && <p role="status">正在加载车辆……</p>}
        {error && <p role="alert">加载车辆失败：{error}</p>}
        {!loading && !error && (
          <VehicleTable vehicles={vehicles} selectedId={selectedId} onSelect={setSelectedId} />
        )}
      </section>

      {selected ? (
        <>
          <TrackChart
            points={points}
            downsample={downsample}
            serverDownsampled={serverDownsampled}
            onToggleDownsample={setDownsample}
            loading={trackLoading}
            error={trackError}
          />
          <SummaryPanel vehicleId={selected.id} />
          <ExportPanel vehicleId={selected.id} />
        </>
      ) : (
        <p className="muted" role="status">
          请选择一辆车
        </p>
      )}
    </main>
  );
}
