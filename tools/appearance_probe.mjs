import { _electron as electron } from 'playwright-core';
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, '..');
const shotDir = path.join(root, 'screenshots');
fs.mkdirSync(shotDir, { recursive: true });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const sample = path.join(root, 'build', 'appearance-sample.jpg');
const mockPort = 17999;

async function waitHttp(url, timeoutMs = 15000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try { const res = await fetch(url); if (res.ok) return true; } catch {}
    await sleep(150);
  }
  return false;
}

function seedConfig(dataDir) {
  fs.mkdirSync(dataDir, { recursive: true });
  fs.writeFileSync(path.join(dataDir, 'config.json'), JSON.stringify({
    api_key: 'sk-appearance-probe-1234', provider: 'deepseek', protocol: 'openai',
    base_url: `http://127.0.0.1:${mockPort}`, model: 'deepseek-flash', voice_id: 'zf_008',
    auto_speak: false, auto_send: true, auto_stop: true, call_barge_in: false,
  }, null, 2));
}

async function main() {
  const mock = spawn(path.join(root, '.venv', 'Scripts', 'python.exe'), ['-u', path.join(root, 'tools', 'mock_deepseek.py'), '--port', String(mockPort)], { cwd: root, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] });
  mock.stderr.on('data', (d) => process.stderr.write(`[mock] ${d}`));
  if (!(await waitHttp(`http://127.0.0.1:${mockPort}/health`))) throw new Error('mock failed');

  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'vc-appearance-'));
  const dataDir = path.join(tmp, 'data');
  const userDataDir = path.join(tmp, 'userData');
  seedConfig(dataDir);
  fs.mkdirSync(userDataDir, { recursive: true });
  const app = await electron.launch({
    executablePath: path.join(root, 'node_modules', 'electron', 'dist', 'electron.exe'),
    args: ['.'], cwd: root, timeout: 60000,
    env: { ...process.env, VOICECHAT_USER_DATA_DIR: userDataDir, VOICECHAT_DATA_DIR: dataDir, VOICECHAT_ALLOW_MULTI: '1' },
  });
  const page = await app.firstWindow({ timeout: 30000 });
  const errors = [];
  page.on('pageerror', (e) => { errors.push(e.message); console.log('[pageerror]', e.message); });
  page.on('console', (m) => { if (m.type() === 'error') { errors.push(m.text()); console.log('[console.error]', m.text()); } });
  const shot = async (name) => { await page.screenshot({ path: path.join(shotDir, name) }); console.log('shot', name); };
  const openSettings = async () => {
    await page.locator('.foot-btn').click();
    await page.waitForSelector('.settings-modal', { timeout: 5000 });
    await page.locator('.settings-tab', { hasText: '通用' }).click();
    await sleep(450);
  };
  const closeSettings = async () => {
    await page.locator('.modal-close-inline').click();
    await page.waitForSelector('.settings-modal', { state: 'detached', timeout: 4000 });
    await sleep(300);
  };
  const saveSettings = async () => {
    await page.locator('.settings-foot .btn-primary').click();
    await page.waitForFunction(() => Array.from(document.querySelectorAll('.toast-text')).some((el) => (el.textContent || '').includes('设置已保存')), null, { timeout: 8000 });
    await sleep(400);
  };
  const ds = () => page.evaluate(() => ({ ...document.documentElement.dataset }));
  const waitDs = (key, val, timeout = 4000) => page.waitForFunction(([k, v]) => document.documentElement.dataset[k] === v, [key, val], { timeout });
  const setRange = async (label, value) => {
    await page.locator(`input[aria-label="${label}"]`).evaluate((el, v) => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
      setter.call(el, String(v));
      el.dispatchEvent(new Event('input', { bubbles: true }));
      el.dispatchEvent(new Event('change', { bubbles: true }));
    }, value);
    await sleep(120);
  };
  const setColor = async (selector, value) => {
    await page.locator(selector).evaluate((el, v) => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
      setter.call(el, v);
      el.dispatchEvent(new Event('input', { bubbles: true }));
      el.dispatchEvent(new Event('change', { bubbles: true }));
    }, value);
    await sleep(150);
  };

  try {
    await page.waitForSelector('.empty-state', { timeout: 60000 });
    await page.waitForFunction(() => (document.querySelector('.engine-pill-text')?.textContent || '').includes('就绪'), null, { timeout: 120000 });
    console.log('Initial ds:', JSON.stringify(await ds()));

    // ----- 1. Inspect appearance panel and live preview changes -----
    await openSettings();
    await page.locator('.appearance-style-grid').scrollIntoViewIfNeeded();
    await sleep(300);
    await shot('ap-01-style-palette.png');

    await page.locator('.appearance-style-card').filter({ hasText: '圆润' }).click();
    await waitDs('uiStyle', 'soft');
    await page.locator('.appearance-palette-card').filter({ hasText: '奶油暖阳' }).click();
    await waitDs('palette', 'warm');
    await page.locator('.accent-dot').nth(3).click(); // teal preset
    await waitDs('accent', 'on');
    await sleep(200);
    const accentColor = await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--accent').trim());
    console.log('accent after dot:', accentColor);
    assert.ok(accentColor.toLowerCase().includes('0d9488') || accentColor.includes('13, 148, 136'), `unexpected accent ${accentColor}`);
    await sleep(350);
    await shot('ap-02-preview-warm-soft.png');

    // Custom palette + custom tone + custom accent (color inputs)
    await page.locator('.appearance-palette-card').filter({ hasText: '自定义' }).click();
    await waitDs('palette', 'custom');
    await setColor('#set-tone-color', '#b06a3c');
    const tone = await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--tone').trim());
    console.log('custom tone:', tone);
    await setColor('input[type="color"][aria-label="自定义强调色"]', '#ff5c8a');
    assert.equal((await ds()).accent, 'on');
    console.log('custom accent:', await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--accent').trim()));
    await page.locator('.appearance-palette-grid').scrollIntoViewIfNeeded();
    await sleep(250);
    await shot('ap-03-palette-custom.png');

    // Upload background, adjust slides
    assert.equal(await page.locator('input[aria-label="背景模糊"]').isDisabled(), true);
    await page.locator('.visually-hidden-input').setInputFiles(sample);
    await page.waitForFunction(() => document.documentElement.dataset.bgImage === 'on', null, { timeout: 15000 });
    await page.waitForSelector('.appearance-bg-thumb img');
    assert.equal(await page.locator('input[aria-label="背景模糊"]').isDisabled(), false);
    await setRange('背景模糊', 16);
    await setRange('背景暗化', 35);
    const vars = await page.evaluate(() => {
      const cs = getComputedStyle(document.documentElement);
      return {
        blur: cs.getPropertyValue('--bg-blur').trim(), dim: cs.getPropertyValue('--bg-dim-alpha').trim(),
        imgLen: cs.getPropertyValue('--bg-image').length, toggle: document.documentElement.dataset.bgImage,
      };
    });
    console.log('bg vars:', vars.blur, vars.dim, vars.imgLen);
    assert.equal(parseFloat(vars.blur), 16); assert.equal(vars.dim, '0.35'); assert.ok(vars.imgLen > 1000);
    await page.locator('.appearance-bg-editor').scrollIntoViewIfNeeded();
    await sleep(350);
    await shot('ap-04-bg-editor.png');

    // Glass mode options preview
    await page.locator('.appearance-glass-card').filter({ hasText: '液态玻璃' }).click();
    await waitDs('glass', 'liquid');
    await setRange('玻璃强度', 78);
    await page.locator('.appearance-glass-grid').scrollIntoViewIfNeeded();
    await sleep(500);
    await shot('ap-05-glass-editor.png');

    // Close WITHOUT saving -> everything reverts.
    await closeSettings();
    let state = await ds();
    console.log('After close w/o save:', JSON.stringify(state));
    assert.notEqual(state.bgImage, 'on'); assert.notEqual(state.glass, 'liquid'); assert.notEqual(state.palette, 'warm'); assert.notEqual(state.uiStyle, 'soft'); assert.notEqual(state.accent, 'on');
    await sleep(400);
    await shot('ap-06-reverted-empty.png');

    // ----- 2. Save light frosted look, verify main UI + chat readability -----
    await openSettings();
    await page.locator('.appearance-style-card').filter({ hasText: '圆润' }).click();
    await page.locator('.appearance-palette-card').filter({ hasText: '清冷雾蓝' }).click();
    await page.locator('.accent-dot').nth(1).click(); // indigo
    await page.locator('.visually-hidden-input').setInputFiles(sample);
    await page.waitForFunction(() => document.documentElement.dataset.bgImage === 'on', null, { timeout: 15000 });
    await page.waitForSelector('.appearance-bg-thumb img');
    await setRange('背景模糊', 14);
    await setRange('背景暗化', 22);
    await page.locator('.appearance-glass-card').filter({ hasText: '毛玻璃' }).click();
    await waitDs('glass', 'frosted');
    await setRange('玻璃强度', 66);
    await saveSettings();
    const savedCfg = JSON.parse(fs.readFileSync(path.join(dataDir, 'config.json'), 'utf8'));
    console.log('saved cfg:', { palette: savedCfg.appearance_palette, style: savedCfg.appearance_ui_style, glass: savedCfg.appearance_glass_mode, accent: savedCfg.appearance_accent, bgLen: savedCfg.appearance_bg_image.length, blur: savedCfg.appearance_bg_blur, dim: savedCfg.appearance_bg_dim, strength: savedCfg.appearance_glass_strength });
    assert.equal(savedCfg.appearance_palette, 'cool'); assert.equal(savedCfg.appearance_ui_style, 'soft'); assert.equal(savedCfg.appearance_glass_mode, 'frosted'); assert.equal(savedCfg.appearance_accent, '#4f6ef7');
    assert.ok(savedCfg.appearance_bg_image.startsWith('data:image/jpeg;base64,') && savedCfg.appearance_bg_image.length <= 4000000);
    await closeSettings();
    await sleep(500);
    await shot('ap-07-main-light-frosted.png');

    // Send message to inspect chat with background & glass composer
    await page.locator('.composer-input').fill('你好，帮我用三句话介绍一下语音助手可以做什么');
    await page.locator('.composer-input').press('Enter');
    await page.waitForFunction(() => !document.querySelector('.send-btn.stop-btn'), null, { timeout: 30000 });
    await page.waitForSelector('.msg-assistant .markdown-body', { timeout: 15000 });
    await sleep(350);
    await shot('ap-08-chat-light-frosted.png');

    // Reload renderer -> persisted appearance should still be applied.
    await page.reload();
    await page.waitForSelector('.app', { timeout: 30000 });
    await sleep(800);
    await page.waitForFunction(() => (document.querySelector('.engine-pill-text')?.textContent || '').includes('就绪'), null, { timeout: 120000 }).catch(() => {});
    state = await ds();
    console.log('After reload:', JSON.stringify({ ...state, bgLen: undefined }));
    assert.equal(state.palette, 'cool'); assert.equal(state.uiStyle, 'soft'); assert.equal(state.glass, 'frosted'); assert.equal(state.bgImage, 'on');

    // ----- 3. Dark theme + liquid glass + violet palette + editorial style -----
    await openSettings();
    await page.locator('.segment').filter({ hasText: '深色' }).click();
    await page.locator('.appearance-style-card').filter({ hasText: '纸感' }).click();
    await page.locator('.appearance-palette-card').filter({ hasText: '紫罗兰梦' }).click();
    await page.locator('.appearance-glass-card').filter({ hasText: '液态玻璃' }).click();
    await setRange('背景模糊', 18);
    await setRange('背景暗化', 45);
    await setRange('玻璃强度', 72);
    await page.locator('.appearance-style-grid').scrollIntoViewIfNeeded();
    await sleep(500);
    await shot('ap-09-settings-dark-editorial-liquid.png');
    await saveSettings();
    await closeSettings();
    await sleep(700);
    await shot('ap-10-main-dark-liquid.png');

    // Style snapshots in dark+background to eyeball all five styles.
    for (const [name, file] of [['硬朗', 'sharp'], ['霓虹', 'neon']]) {
      await openSettings();
      await page.locator('.appearance-style-card').filter({ hasText: name }).click();
      await saveSettings();
      await closeSettings();
      await sleep(650);
      await shot(`ap-11-main-dark-${file}.png`);
    }

    // ----- 4. Reset appearance to defaults, save, verify config cleared -----
    await openSettings();
    await page.getByRole('button', { name: /恢复默认外观/ }).click();
    await sleep(250);
    await saveSettings();
    const resetCfg = JSON.parse(fs.readFileSync(path.join(dataDir, 'config.json'), 'utf8'));
    console.log('reset cfg:', { bg: resetCfg.appearance_bg_image === '' ? '(empty)' : resetCfg.appearance_bg_image.slice(0, 30), blur: resetCfg.appearance_bg_blur, dim: resetCfg.appearance_bg_dim, glass: resetCfg.appearance_glass_mode, strength: resetCfg.appearance_glass_strength, accent: resetCfg.appearance_accent, palette: resetCfg.appearance_palette, tone: resetCfg.appearance_tone, style: resetCfg.appearance_ui_style });
    assert.equal(resetCfg.appearance_bg_image, ''); assert.equal(resetCfg.appearance_glass_mode, 'off'); assert.equal(resetCfg.appearance_accent, ''); assert.equal(resetCfg.appearance_palette, 'mono'); assert.equal(resetCfg.appearance_ui_style, 'minimal');
    await closeSettings();
    state = await ds();
    console.log('After reset:', JSON.stringify(state));
    assert.notEqual(state.bgImage, 'on'); assert.notEqual(state.glass, 'liquid');

    if (errors.length) throw new Error(`page errors: ${errors.join(' | ')}`);
    console.log('APPEARANCE PROBE OK');
  } finally {
    try { await app.close(); } catch {}
    try { mock.kill(); } catch {}
  }
}

main().catch((err) => { console.error('PROBE FAILED:', err?.stack || err); process.exitCode = 1; });
