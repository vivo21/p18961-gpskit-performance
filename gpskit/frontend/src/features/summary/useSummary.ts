import { useCallback, useEffect, useState } from 'react';
import { api } from '../../api';
import type { SummaryResponse } from '../../types';

export interface SummaryState {
  summary: SummaryResponse | null;
  loading: boolean;
  error: string | null;
  message: string | null;
  reload: () => void;
  recompute: () => Promise<void>;
}

/** 参考解：读取服务端持久化的按日汇总表；重算只针对所选日期区间（后端增量重算）。 */
export function useSummary(vehicleId: number | null): SummaryState {
  const [summary, setSummary] = useState<SummaryResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    if (!vehicleId) {
      setSummary(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setError(null);
    api
      .summary(vehicleId)
      .then((result) => {
        if (!cancelled) setSummary(result);
      })
      .catch((exc: unknown) => {
        if (!cancelled) setError(exc instanceof Error ? exc.message : '加载汇总失败');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [vehicleId, version]);

  const reload = useCallback(() => setVersion((v) => v + 1), []);

  const recompute = useCallback(async () => {
    if (!vehicleId || !summary) return;
    setMessage(null);
    setError(null);
    try {
      const result = await api.recompute(vehicleId, summary.from_date, summary.to_date);
      setMessage(`已重算 ${result.rows} 天`);
      reload();
    } catch (exc: unknown) {
      setError(exc instanceof Error ? exc.message : '重算失败');
    }
  }, [vehicleId, summary, reload]);

  return { summary, loading, error, message, reload, recompute };
}
