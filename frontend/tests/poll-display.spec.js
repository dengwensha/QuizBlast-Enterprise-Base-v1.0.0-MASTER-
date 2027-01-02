import { test, expect } from '@playwright/test';

test('POLL-01C-03 display refresh, F5 and closed snapshot', async ({ page }) => {
  const id = 'a'.repeat(32);
  const key = 'b'.repeat(43);
  const question = 'Which material?\nChoose one.';
  const option = 'Steel\nHigh grade';
  const longOption = 'X'.repeat(160);
  let count = 0;
  let status = 'open';
  const received = [];
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.route('**/api/**', async route => {
    if (new URL(route.request().url()).pathname === '/api/release-features') return route.fulfill({json:{poll_enabled:true}});
    received.push({ url: route.request().url(), method: route.request().method(),
                    credential: route.request().headers().authorization });
    if (!route.request().url().includes('/poll-sessions/' + id + '/display-results') ||
        route.request().headers().authorization !== 'Bearer ' + key) {
      return route.fulfill({ status: 403, json: { detail: 'forbidden' } });
    }
    return route.fulfill({ json: {
      session_id: id, question, status, total_votes: count,
      registered_participants: 3, response_rate_percent: count ? count / 3 * 100 : 0,
      options: [
        { index: 0, label: option, votes: count, percent: count ? 100 : 0 },
        { index: 1, label: longOption, votes: 0, percent: 0 },
      ],
    } });
  });
  await page.goto('http://localhost:5173/#poll-display=' + id + '&key=' + key);
  const heading = page.getByRole('heading', { name: /Which material\?/ });
  await expect(heading).toBeVisible();
  await expect(heading).toHaveCSS('white-space', 'pre-wrap');
  expect(await heading.textContent()).toBe(question);
  const labels = page.locator('.qb-poll-display__label>span');
  await expect(labels.nth(0)).toHaveCSS('white-space', 'pre-wrap');
  expect(await labels.nth(0).textContent()).toBe(option);
  await expect(labels.nth(1)).toHaveCSS('overflow-wrap', 'anywhere');
  expect(await labels.nth(1).textContent()).toBe(longOption);
  await page.setViewportSize({ width: 320, height: 720 });
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.setViewportSize({ width: 1280, height: 720 });
  await expect(page.getByTestId('poll-display-total')).toHaveText('0');
  count = 2;
  await expect(page.getByTestId('poll-display-total')).toHaveText('2', { timeout: 7000 });
  await expect(page.getByRole('progressbar', { name: 'Steel High grade', exact: true })).toHaveAttribute('aria-valuenow', '100');
  await page.reload();
  await expect(page.getByTestId('poll-display-total')).toHaveText('2');
  status = 'closed';
  await expect(page.getByText('Anket tamamlandı')).toBeVisible({ timeout: 7000 });
  await expect(page.getByTestId('poll-display-total')).toHaveText('2');
  expect(received.length).toBeGreaterThanOrEqual(3);
  expect(received.every(x => x.method === 'GET' && x.credential === 'Bearer ' + key)).toBe(true);
  expect(errors).toEqual([]);
});

test('POLL-01C-03 invalid display key rejects without calling API', async ({ page }) => {
  let calls = 0;
  await page.route('**/api/**', async route => {
    if (new URL(route.request().url()).pathname === '/api/release-features') return route.fulfill({json:{poll_enabled:true}}); calls += 1; await route.abort(); });
  await page.goto('http://localhost:5173/#poll-display=bad&key=bad');
  await expect(page.getByRole('alert')).toHaveText('Display bağlantısı geçersiz.');
  expect(calls).toBe(0);
});
