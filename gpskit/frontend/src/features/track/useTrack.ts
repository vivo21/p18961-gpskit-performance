import { useEffect, useState } from 'react';
import { api } from '../../api';
import type { Point } from '../../types';

export interface TrackState {
  points: Point[];
  loading: boolean;
  error: string | null;
  serverDownsampled: boolean;
}

/** 参考解：直接调用 /track，由服务端按 1 分钟抽稀；请求序号/取消标记保证旧响应不覆盖新结果。 */
export function useTrack(
  vehicleId: number | null,
  start: string,
  end: string,
  downsample: boolean,
): TrackState {
  const [points, setPoints] = useState<Point[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [serverDownsampled, setServerDownsampled] = useState(false);

  useEffect(() => {
    if (!vehicleId || !start || !end) {
      setPoints([]);
      setLoading(false);
      setError(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setError(null);
    api
      .track(vehicleId, start, end, downsample)
      .then((result) => {
        if (cancelled) return;
        setPoints(result.points);
        setServerDownsampled(result.downsampled);
      })
      .catch((exc: unknown) => {
        if (cancelled) return;
        setError(exc instanceof Error ? exc.message : '加载轨迹失败');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [vehicleId, start, end, downsample]);

  return { points, loading, error, serverDownsampled };
}
