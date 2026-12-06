import assert from 'node:assert/strict';
import { mkdir } from 'node:fs/promises';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { resolve } from 'node:path';
import { createInterface } from 'node:readline';
import { chromium } from 'playwright-core';
import { OrthographicCamera, Vector3 } from 'three';

const py =
  process.env.CHESS_PYTHON ??
  resolve(process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python');
const server = spawn(py, ['-u', 'tests/browser_station.py'], {
  windowsHide: true,
  stdio: ['ignore', 'pipe', 'inherit'],
});
const output = createInterface({ input: server.stdout });
let browser;
try {
  const port = await Promise.race([
    once(output, 'line').then(([line]) => Number(line)),
    once(server, 'exit').then(([code]) => {
      throw Error('Station exited ' + code);
    }),
  ]);
  assert.ok(port > 0);
  browser = await chromium.launch({
    headless: true,
    executablePath: process.env.CHESS_BROWSER || undefined,
    args: ['--enable-unsafe-swiftshader', '--use-angle=swiftshader'],
  });
  const desktop = await browser.newPage({ viewport: { width: 1440, height: 920 }, deviceScaleFactor: 1 });
  const mobile = await browser.newPage({
    viewport: { width: 390, height: 844 },
    isMobile: true,
    hasTouch: true,
  });
  const errors = [],
    held = new Set();
  for (const page of [desktop, mobile]) {
    page.on('pageerror', (e) => errors.push(String(e)));
    page.on('response', async (response) => {
      if (!response.url().endsWith('/api/state')) return;
      try {
        const state = await response.json();
        for (const piece of state.station.pieces) if (piece.location === 'tool') held.add(piece.color);
      } catch {
        /* Navigation can cancel a poll. */
      }
    });
  }
  const url = 'http://127.0.0.1:' + port;
  const load = async (page) => {
    await page.bringToFront();
    await page.goto(url);
    await page.waitForSelector('.connected');
    await page.waitForSelector('.scene-canvas canvas');
    await page
      .waitForFunction(() => !document.querySelector('.loading'), null, { timeout: 60000, polling: 100 })
      .catch(async (error) => {
        console.error('CAD loading status:', await page.locator('.loading').allTextContents(), errors);
        await page.screenshot({ path: 'test-results/loading-error.png' });
        throw error;
      });
  };
  async function clickSquare(page, square, touch = false) {
    const rect = await page.locator('.scene-canvas canvas').boundingBox();
    const span = Math.max(0.283, (0.289 * rect.height) / rect.width),
      pixel = (rect.height * 0.029) / span;
    const x = rect.x + rect.width / 2 + ('abcdefgh'.indexOf(square[0]) - 3.5) * pixel;
    const y = rect.y + rect.height / 2 - (Number(square[1]) - 4.5) * pixel;
    if (touch) await page.touchscreen.tap(x, y);
    else await page.mouse.click(x, y);
  }
  async function clickWhiteClock(page) {
    const rect = await page.locator('.scene-canvas canvas').boundingBox(),
      aspect = rect.width / rect.height;
    const span = Math.max(0.535, 0.65 / aspect),
      camera = new OrthographicCamera(
        (-span * aspect) / 2,
        (span * aspect) / 2,
        span / 2,
        -span / 2,
        0.005,
        8,
      );
    const inScene = (x, y, z) => new Vector3(-0.135 + y / 1000, 0.275 + z / 1000, -0.164 + x / 1000);
    const target = inScene(0, 311.5, -153).lerp(inScene(0, 35, 0), 0.36);
    camera.position.copy(target).add(new Vector3(0.2, 0.78, 0.85));
    camera.lookAt(target);
    camera.updateMatrixWorld();
    const pixel = inScene(174, 150, -123).project(camera);
    await page.mouse.click(
      rect.x + ((1 + pixel.x) * rect.width) / 2,
      rect.y + ((1 - pixel.y) * rect.height) / 2,
    );
  }
  await mkdir('test-results', { recursive: true });
  await load(desktop);
  await desktop.waitForTimeout(350);
  await desktop.screenshot({ path: 'test-results/station-desktop.png' });
  await desktop.getByRole('button', { name: 'เริ่มเกม', exact: true }).click();
  await desktop.getByRole('heading', { name: 'ตาของคุณ' }).waitFor();
  await desktop.getByRole('button', { name: 'มุมบน', exact: true }).click();
  await clickSquare(desktop, 'e2');
  await desktop
    .locator('.selection')
    .filter({ hasText: 'e2' })
    .waitFor({ timeout: 8000 })
    .catch(async (e) => {
      await desktop.screenshot({ path: 'test-results/select-error.png' });
      console.error('Selection', await desktop.locator('.instruction').textContent(), errors);
      throw e;
    });
  await desktop.screenshot({ path: 'test-results/selected-pawn.png' });
  await clickSquare(desktop, 'e5');
  await desktop.getByText('ช่อง e5 เดินไปไม่ได้', { exact: true }).waitFor();
  await clickSquare(desktop, 'e4');
  await desktop.getByRole('button', { name: 'กดนาฬิกาขาว', exact: true }).waitFor();
  await load(desktop);
  await desktop.getByRole('button', { name: 'กดนาฬิกาขาว', exact: true }).waitFor();
  await clickWhiteClock(desktop);
  await desktop.waitForFunction(
    () => document.querySelector('.moves li b:nth-of-type(2)')?.textContent?.trim(),
    {},
    { timeout: 45000 },
  );
  await desktop.getByRole('heading', { name: 'ตาของคุณ' }).waitFor({ timeout: 20000 });
  assert.ok(held.has('white') && held.has('black'), 'both actually lifted during simulated moves');
  await desktop.screenshot({ path: 'test-results/playing-desktop.png' });
  await desktop.close();
  await load(mobile);
  await mobile.screenshot({ path: 'test-results/station-mobile.png', fullPage: true });
  assert.ok(await mobile.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
  await mobile.getByRole('button', { name: 'มุมบน', exact: true }).tap();
  await clickSquare(mobile, 'g1', true);
  await mobile.locator('.selection').filter({ hasText: 'g1' }).waitFor();
  await clickSquare(mobile, 'f3', true);
  await mobile.getByRole('button', { name: 'กดนาฬิกาขาว', exact: true }).waitFor();
  const final = await (await mobile.request.get(url + '/api/state')).json();
  assert.equal(final.history[0].uci, 'e2e4');
  assert.equal(final.history[2].uci, 'g1f3');
  assert.deepEqual(errors, []);
  console.log(
    '3D clicks, illegal move, reload, both physical pickups, engine reply, clocks and mobile touch passed:',
    final.history.map((m) => m.san).join(' '),
  );
} finally {
  await browser?.close();
  output.close();
  server.kill();
}
