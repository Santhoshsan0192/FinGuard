import { test, expect } from '@playwright/test';

test.describe('Phase 8A — Shadow Persistent Workflow Verification', () => {

  test('Unauthenticated users are redirected to login when accessing /analyst/shadow', async ({ page }) => {
    await page.goto('/analyst/shadow');
    await expect(page).toHaveURL(/.*\/login/);
  });

  test('Analyst logs in, views persisted shadow batch SHADOW-PHASE7B-TEST-0001, verifies SHAP, and returns to production', async ({ page }) => {
    // 1. Authenticate through standard login flow
    await page.goto('/login');
    await page.fill('input[type="text"]', 'analyst');
    await page.fill('input[type="password"]', 'analyst123');
    await page.click('button[type="submit"]');

    // Wait for landing on analyst dashboard
    await expect(page).toHaveURL(/.*\/analyst/);

    // 2. Navigate to Shadow Dashboard
    await page.click('a:has-text("Shadow Model")');
    await expect(page).toHaveURL(/.*\/analyst\/shadow/);

    // 3. Verify Isolated Shadow Banner & Batch Metadata
    await expect(page.getByText('Isolated Shadow Mode')).toBeVisible();
    await expect(page.getByText('SHADOW-PHASE7B-TEST-0001')).toBeVisible();
    await expect(page.getByText('XGBoost-v3.0-behavioural-397').first()).toBeVisible();
    await expect(page.getByText('NONE_RAW_MIRROR (is_calibrated=false)')).toBeVisible();

    // 4. Verify KPI Cards against persisted 20-transaction batch
    await expect(page.getByText('Total Scored in Batch')).toBeVisible();
    await expect(page.getByText('20', { exact: true }).first()).toBeVisible();
    await expect(page.getByText('Flagged Alerts (Med + High)')).toBeVisible();
    await expect(page.getByText('2', { exact: true }).first()).toBeVisible();

    // 5. Verify Risk Distribution reconciles to 20 Scored (18 Low, 1 Medium, 1 High)
    await expect(page.getByRole('heading', { name: 'Risk Distribution' })).toBeVisible();
    await expect(page.getByText('20 Scored')).toBeVisible();
    await expect(page.getByText('18', { exact: true }).first()).toBeVisible(); // Low
    await expect(page.getByText('90.0%')).toBeVisible(); // Low percentage

    // 6. Verify Top Risk Drivers render
    await expect(page.getByRole('heading', { name: 'Top Risk Drivers' })).toBeVisible();
    await expect(page.getByText('TransactionAmt')).toBeVisible();

    // 7. Verify Alerts Queue and TreeSHAP attribution
    await expect(page.getByText('Shadow Alerts Queue')).toBeVisible();
    await expect(page.getByText('Tx #3459435')).toBeVisible();
    await expect(page.getByText('Tx #3459434')).toBeVisible();

    // Click on Tx #3459435 and verify TreeSHAP attribution
    await page.click('text=Tx #3459435');
    await expect(page.getByText('Viewing transaction #3459435')).toBeVisible({ timeout: 10000 });
    await expect(page.getByText('Explainable AI: Risk Driver Attribution')).toBeVisible();
    await expect(page.getByText('V258').first()).toBeVisible();

    // 8. Return to Production Dashboard
    await page.click('text=Return to Production');
    await expect(page).toHaveURL(/.*\/analyst/);
    await expect(page.locator('h1').filter({ hasText: 'Fraud Analyst Overview' })).toBeVisible();
    await expect(page.getByText('2,200 Scored', { exact: true })).toBeVisible();
  });
});
