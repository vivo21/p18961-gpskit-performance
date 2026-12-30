import { useCallback, useEffect, useState } from 'react';
import { api } from '../api';
import type { Vehicle } from '../types';

export interface VehiclesState {
  vehicles: Vehicle[];
  total: number;
  loading: boolean;
  error: string | null;
  reload: () => void;
}

export function useVehicles(): VehiclesState {
  const [vehicles, setVehicles] = useState<Vehicle[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    api
      .listVehicles(50, 0)
      .then((page) => {
        if (cancelled) return;
        setVehicles(page.items);
        setTotal(page.total);
      })
      .catch((exc: unknown) => {
        if (cancelled) return;
        setError(exc instanceof Error ? exc.message : '加载车辆失败');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [version]);

  const reload = useCallback(() => setVersion((v) => v + 1), []);
  return { vehicles, total, loading, error, reload };
}
