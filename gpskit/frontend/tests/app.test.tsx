import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import App from '../src/App';

const payload = {
  items: [
    {
      id: 1,
      plate_no: '沪A10001',
      driver_name: '王伟',
      fleet: 'north',
      model: '电动重卡',
      online: true,
      latest: { id: 10, ts: '2026-03-05T08:00:00Z', lat: 0.0, lon: 121.0, speed_kmh: 60, heading: 90, mileage_km: null },
    },
  ],
  total: 1,
  limit: 50,
  offset: 0,
};

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe('车辆列表首屏', () => {
  it('显示号牌、司机与在线状态', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => ({ ok: true, status: 200, json: async () => payload })),
    );
    render(<App />);
    expect(await screen.findByText('沪A10001')).toBeTruthy();
    expect(screen.getByText('王伟')).toBeTruthy();
    expect(screen.getByText('在线')).toBeTruthy();
  });

  it('请求失败时显示错误提示', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => ({
        ok: false,
        status: 500,
        json: async () => ({ error: { code: 'INTERNAL_ERROR', message: '服务内部错误' } }),
      })),
    );
    render(<App />);
    expect(await screen.findByRole('alert')).toBeTruthy();
  });
});
