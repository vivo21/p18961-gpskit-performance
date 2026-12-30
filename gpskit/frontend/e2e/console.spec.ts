import { expect, test } from '@playwright/test';

test('车辆列表首屏显示号牌与在线状态', async ({ page }) => {
  await page.route('**/api/vehicles?**', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        items: [
          {
            id: 1,
            plate_no: '沪A10001',
            driver_name: '王伟',
            fleet: 'north',
            model: '电动重卡',
            online: true,
            latest: {
              id: 10,
              ts: '2026-03-05T08:00:00Z',
              lat: 0.0,
              lon: 121.0,
              speed_kmh: 60,
              heading: 90,
              mileage_km: null,
            },
          },
        ],
        total: 1,
        limit: 50,
        offset: 0,
      }),
    }),
  );
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'gpskit 车队轨迹台' })).toBeVisible();
  await expect(page.getByRole('button', { name: '沪A10001' })).toBeVisible();
  await expect(page.getByText('在线')).toBeVisible();
});
