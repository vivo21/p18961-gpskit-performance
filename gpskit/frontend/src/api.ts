import type {
  RecomputeResponse,
  SummaryResponse,
  TrackResponse,
  TrajectoryResponse,
  Vehicle,
  VehiclePage,
} from './types';

export function apiKey(): string {
  const fromStorage = typeof localStorage !== 'undefined' ? localStorage.getItem('gpskit_api_key') : null;
  return (import.meta.env.VITE_GPSKIT_API_KEY as string | undefined) || fromStorage || 'gps-admin-local';
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    ...init,
    headers: {
      'X-API-Key': apiKey(),
      ...(init?.headers ?? {}),
    },
  });
  if (!response.ok) {
    let message = `请求失败（${response.status}）`;
    try {
      const body = await response.json();
      if (body?.error?.message) message = body.error.message;
    } catch {
      // 保留默认错误文案
    }
    throw new Error(message);
  }
  return (await response.json()) as T;
}

export const api = {
  listVehicles(limit = 50, offset = 0): Promise<VehiclePage> {
    return request<VehiclePage>(`/api/vehicles?limit=${limit}&offset=${offset}`);
  },
  getVehicle(id: number): Promise<Vehicle> {
    return request<Vehicle>(`/api/vehicles/${id}`);
  },
  trajectory(id: number, start: string, end: string, limit = 10000): Promise<TrajectoryResponse> {
    const qs = new URLSearchParams({ start, end, limit: String(limit), downsample: 'false' });
    return request<TrajectoryResponse>(`/api/vehicles/${id}/trajectory?${qs.toString()}`);
  },
  track(id: number, start: string, end: string, downsample = true): Promise<TrackResponse> {
    const qs = new URLSearchParams({ start, end, downsample: String(downsample) });
    return request<TrackResponse>(`/api/vehicles/${id}/track?${qs.toString()}`);
  },
  summary(id: number): Promise<SummaryResponse> {
    return request<SummaryResponse>(`/api/vehicles/${id}/summary`);
  },
  recompute(id: number, fromDate: string, toDate: string): Promise<RecomputeResponse> {
    return request<RecomputeResponse>(`/api/vehicles/${id}/summary/recompute`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ from_date: fromDate, to_date: toDate }),
    });
  },
  exportUrl(id: number, start: string, end: string): string {
    const qs = new URLSearchParams({ start, end });
    return `/api/vehicles/${id}/trajectory/export?${qs.toString()}`;
  },
  async exportFetch(id: number, start: string, end: string): Promise<Response> {
    const qs = new URLSearchParams({ start, end });
    const response = await fetch(`/api/vehicles/${id}/trajectory/export?${qs.toString()}`, {
      headers: { 'X-API-Key': apiKey() },
    });
    if (!response.ok) {
      let message = `导出失败（${response.status}）`;
      try {
        const body = await response.json();
        if (body?.error?.message) message = body.error.message;
      } catch {
        // 保留默认错误文案
      }
      throw new Error(message);
    }
    return response;
  },
};
