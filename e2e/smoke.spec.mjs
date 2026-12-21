/**
 * Opt-in Playwright E2E smoke suite for AMAL (SALAM).
 *
 * Usage (once `@playwright/test` and Chromium are installed):
 *   npm install -D @playwright/test && npx playwright install chromium
 *   # With the app running on http://127.0.0.1:5173 (via start.bat or npm run dev):
 *   npx playwright test e2e/smoke.spec.mjs
 */
import { test, expect } from '@playwright/test';

const BASE_URL = process.env.E2E_BASE_URL || 'http://127.0.0.1:5173';

test.describe('AMAL core frontend smoke flows', () => {
  test('switches cleanly between Arabic RTL and English LTR routes', async ({ page }) => {
    await page.goto(`${BASE_URL}/ar`);
    await expect(page.locator('html')).toHaveAttribute('lang', 'ar');
    await expect(page.locator('html')).toHaveAttribute('dir', 'rtl');

    await page.goto(`${BASE_URL}/en`);
    await expect(page.locator('html')).toHaveAttribute('lang', 'en');
    await expect(page.locator('html')).toHaveAttribute('dir', 'ltr');
  });

  test('renders 2-step OTP registration form and validates weak inputs client-side', async ({ page }) => {
    await page.goto(`${BASE_URL}/en/register`);
    await expect(page.locator('input[type="email"]')).toBeVisible();
    await expect(page.locator('input[type="password"]').first()).toBeVisible();

    await page.locator('button[type="submit"]').click();
    await expect(page.locator('html')).toHaveAttribute('lang', 'en');
    await expect(page).toHaveURL(/\/en\/register/);
  });

  test('loads multimodal studio in English without console errors or hardcoded Arabic disclaimer header', async ({ page }) => {
    const errors = [];
    page.on('pageerror', (err) => errors.push(err.message));

    await page.goto(`${BASE_URL}/en/multimodal`);
    await expect(page.locator('main')).toBeVisible();
    await expect(page.getByText('تنبيه علمي وأخلاقي')).toHaveCount(0);
    expect(errors).toEqual([]);
  });
});
