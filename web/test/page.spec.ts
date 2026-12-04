import { expect, test, type Page } from '@playwright/test';

async function noSidewaysOverflow(page: Page) {
  const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(over).toBeLessThanOrEqual(0);
}

async function controlsInsideCards(page: Page) {
  const escaped = await page.evaluate(() => {
    const bad: string[] = [];
    for (const card of document.querySelectorAll('.card')) {
      const box = card.getBoundingClientRect();
      for (const c of card.querySelectorAll('select, button:not(.tok), canvas')) {
        const r = c.getBoundingClientRect();
        if (r.width && (r.left < box.left - 0.5 || r.right > box.right + 0.5)) bad.push(c.id || c.tagName);
      }
    }
    return bad;
  });
  expect(escaped).toEqual([]);
}

for (const width of [375, 1024]) {
  test.describe(`at ${width}px with fallback fonts`, () => {
    test.beforeEach(async ({ page }) => {
      await page.setViewportSize({ width, height: 900 });
      await page.addInitScript(() => {
        document.addEventListener('DOMContentLoaded', () => {
          const s = document.createElement('style');
          s.textContent = '* { font-family: Verdana, sans-serif !important; }';
          document.head.append(s);
        });
      });
      await page.goto('/');
    });

    test('every example renders source, diagnostics and a CFG without overflow', async ({ page }) => {
      const select = page.getByRole('combobox', { name: 'Example program' });
      const count = await select.locator('option').count();
      expect(count).toBe(6);
      for (let i = 0; i < count; i++) {
        await select.selectOption({ index: i });
        await expect(page.getByRole('region', { name: 'Source code' }).getByRole('button').first()).toBeVisible();
        await expect(page.getByRole('list', { name: 'Diagnostics' }).getByRole('listitem').first()).toBeVisible();
        const painted = await page.getByRole('img', { name: 'Control-flow graph' }).evaluate((c: HTMLCanvasElement) => {
          const d = c.getContext('2d')!.getImageData(0, 0, c.width, c.height).data;
          let ink = 0;
          for (let j = 3; j < d.length; j += 4) if (d[j] > 0) ink++;
          return ink;
        });
        expect(painted).toBeGreaterThan(500);
        await noSidewaysOverflow(page);
        await controlsInsideCards(page);
      }
    });

    test('hovering a name shows its narrowed type', async ({ page }) => {
      await page.getByRole('combobox', { name: 'Example program' }).selectOption({ label: 'Narrowing' });
      const narrowed = page.getByRole('button', { name: 'maybe: int (line 39)' });
      await narrowed.hover();
      await expect(page.getByRole('status', { name: 'Inferred type' })).toContainText('maybe: int');
      await page.getByRole('button', { name: 'maybe: int | None (line 37)' }).focus();
      await expect(page.getByRole('status', { name: 'Inferred type' })).toContainText('maybe: int | None');
    });

    test('stepping through the CFG shows narrowing on each edge', async ({ page }) => {
      await page.getByRole('combobox', { name: 'Example program' }).selectOption({ label: 'Narrowing' });
      await page.getByRole('combobox', { name: 'Function' }).selectOption({ label: 'parse_port (line 4)' });
      await expect(page.getByRole('heading', { name: /Block 1 of \d+: entry/ })).toBeVisible();
      const types = page.getByRole('table', { name: 'Types on entry' });
      await expect(types.getByRole('row', { name: 'text str | None' })).toBeVisible();
      const edges = page.getByRole('list', { name: 'Edges out' });
      await expect(edges.getByRole('listitem').filter({ hasText: 'when (text is None)' })).toContainText('text becomes None');
      await expect(edges.getByRole('listitem').filter({ hasText: 'when not (text is None)' })).toContainText('text becomes str');
      await page.getByRole('button', { name: 'Next block' }).click();
      await expect(page.getByRole('heading', { name: /Block 2 of/ })).toBeVisible();
      await page.getByRole('button', { name: 'Next block' }).click();
      await expect(types.getByRole('row', { name: 'text str' }).first()).toBeVisible();
      await page.getByRole('button', { name: 'Previous block' }).click();
      await expect(page.getByRole('heading', { name: /Block 2 of/ })).toBeVisible();
    });

    test('diagnostics carry codes and suggestions', async ({ page }) => {
      await page.getByRole('combobox', { name: 'Example program' }).selectOption({ label: 'Narrowing' });
      const item = page.getByRole('list', { name: 'Diagnostics' }).getByRole('listitem').filter({ hasText: '[union-attr]' });
      await expect(item).toContainText('has no attribute "title"');
      await expect(item).toContainText('is not None');
      await page.getByRole('combobox', { name: 'Example program' }).selectOption({ label: 'Hindley-Milner mode' });
      await expect(page.getByRole('list', { name: 'Diagnostics' })).toContainText('def [T1] (a: T1, b: T1) -> T1');
    });
  });
}
