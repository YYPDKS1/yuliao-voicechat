// Lite installer E2E: no bundled models, light speech defaults, one-click download UI.
// Usage: node tests/e2e_lite.mjs
import { _electron as electron } from 'playwright-core';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, '..');
const electronExe = path.join(root, 'node_modules', 'electron', 'dist', 'electron.exe');
const shotDir = path.join(root, 'screenshots');
fs.mkdirSync(shotDir, { recursive: true });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

let passed = 0;
async function step(name, fn) {
  const started = Date.now();
  try {
    await fn();
    passed += 1;
    console.log(`PASS  ${name} (${((Date.now() - started) / 1000).toFixed(1)}s)`);
  } catch (err) {
    console.log(`FAIL  ${name}: ${err?.stack || err}`);
    throw err;
  }
}

function seedConfig(dataDir) {
  fs.mkdirSync(dataDir, { recursive: true });
  fs.writeFileSync(
    path.join(dataDir, 'config.json'),
    JSON.stringify(
      {
        api_key: 'sk-lite-e2e-key-1234',
        provider: 'deepseek',
        protocol: 'openai',
        base_url: 'http://127.0.0.1:17999',
        model: 'deepseek-flash',
        thinking: false,
        // Intentionally keep the full-edition defaults: lite startup must switch them automatically.
        tts_engine: 'breeze',
        stt_engine: 'local',
        auto_speak: true,
        auto_send: true,
        auto_stop: true,
        asr_language: 'auto',
      },
      null,
      2,
    ),
  );
}

const TOTAL_SIZE = 3_804_777_524; // 3,568,844,480 + 72,930,161 + 163,002,883
const BREEZE_SIZE = 3_641_774_641;

const nowSec = () => Math.floor(Date.now() / 1000);
function makeJob(mode, patch = {}) {
  const includeAsr = mode === 'all' || mode === 'sensevoice';
  return {
    state: 'running',
    mode,
    include_asr: includeAsr,
    current: 'breeze_model',
    current_label: 'Breeze TTS 2 权重（Q8_0 GGUF）',
    phase: 'downloading',
    downloaded: 700_000_000,
    total: mode === 'breeze' ? BREEZE_SIZE : TOTAL_SIZE,
    percent: 20,
    overall_percent: 20,
    speed_bps: 26_214_400,
    eta_sec: 120,
    message: '正在下载 Breeze TTS 2 权重（Q8_0 GGUF）…',
    error: null,
    started_at: nowSec() - 5,
    updated_at: nowSec(),
    finished_at: null,
    components: mode === 'all' ? ['breeze_model', 'breeze_runtime', 'sensevoice'] : ['breeze_model', 'breeze_runtime'],
    completed: [],
    ...patch,
  };
}

function patchStatus(base, sim) {
  const data = JSON.parse(JSON.stringify(base));
  data.bundled = false;
  data.paths = data.paths || {};
  if (sim.state === 'idle') {
    data.job = null;
    data.running = false;
    return data;
  }
  if (sim.state === 'runningBreeze') {
    data.job = makeJob('breeze', {
      overall_percent: 37.5,
      percent: 37.5,
      downloaded: 1_365_665_490,
      eta_sec: 95,
      message: '正在下载 Breeze TTS 2 权重（Q8_0 GGUF）…',
    });
    data.running = true;
    return data;
  }
  if (sim.state === 'cancelled') {
    data.job = makeJob('breeze', {
      state: 'cancelled',
      phase: 'cancelled',
      overall_percent: 37.5,
      speed_bps: 0,
      eta_sec: null,
      message: '已取消下载；已下载的部分会保留，再次下载将从断点继续',
      finished_at: nowSec(),
    });
    data.running = false;
    return data;
  }
  if (sim.state === 'runningAll') {
    data.job = makeJob('all', {
      overall_percent: 58.2,
      percent: 58.2,
      downloaded: 2_214_000_000,
      eta_sec: 60,
      current: 'sensevoice',
      current_label: 'SenseVoice 语音识别模型',
      message: '正在下载 SenseVoice 语音识别模型…',
      completed: ['breeze_model', 'breeze_runtime'],
    });
    data.running = true;
    return data;
  }
  if (sim.state === 'doneAll') {
    data.installed = { breeze: true, asr: true, all: true };
    data.components = (data.components || []).map((c) => ({ ...c, installed: true }));
    data.job = {
      ...makeJob('all', {
        state: 'done',
        phase: 'done',
        overall_percent: 100,
        percent: 100,
        downloaded: TOTAL_SIZE,
        speed_bps: 0,
        eta_sec: 0,
        finished_at: nowSec(),
        message: 'Breeze TTS 2 与 SenseVoice 已部署完成，本地语音引擎正在加载',
        completed: ['breeze_model', 'breeze_runtime', 'sensevoice'],
      }),
      current: null,
      current_label: '',
    };
    data.running = false;
    return data;
  }
  return data;
}

async function main() {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'vc-e2e-lite-'));
  const dataDir = path.join(tmp, 'data');
  const userDataDir = path.join(tmp, 'userData');
  const modelsRoot = path.join(tmp, 'local-models');
  fs.mkdirSync(userDataDir, { recursive: true });
  seedConfig(dataDir);

  let app;
  let failed = false;
  try {
    const env = {
      ...process.env,
      VOICECHAT_USER_DATA_DIR: userDataDir,
      VOICECHAT_DATA_DIR: dataDir,
      VOICECHAT_LITE: '1',
      VOICECHAT_LOCAL_MODELS_DIR: modelsRoot,
    };
    delete env.VOICECHAT_FAKE_AUDIO;
    delete env.VOICECHAT_MODELS_DIR;
    delete env.VOICECHAT_BREEZE_DIR;

    app = await electron.launch({
      executablePath: electronExe,
      args: ['.'],
      cwd: root,
      env,
      timeout: 60000,
    });
    const page = await app.firstWindow({ timeout: 30000 });
    const pageErrors = [];
    page.on('pageerror', (err) => pageErrors.push(err.message));
    page.on('console', (msg) => {
      if (msg.type() === 'error') {
        pageErrors.push(msg.text());
        console.log('  [console.error]', msg.text());
      }
    });

    // Intercept only the local-model endpoints to exercise the full download UX without 3.8GB traffic.
    let sim = { state: 'idle' };
    let realStatus = null;
    let allPolls = 0;
    const baseUrl = await page.evaluate(async () => (await window.voiceChat.getBackendInfo()).baseUrl);
    const api = `${baseUrl}/api/models/local`;

    await page.route('**/api/models/local/**', async (route) => {
      const req = route.request();
      const url = req.url();
      if (url.endsWith('/status') && req.method() === 'GET') {
        const response = await route.fetch();
        realStatus = await response.json();
        if (sim.state === 'runningAll') {
          allPolls += 1;
          if (allPolls >= 2) sim = { state: 'doneAll' };
        }
        const data = sim.state === 'idle' ? realStatus : patchStatus(realStatus, sim);
        await route.fulfill({ response, json: data });
        return;
      }
      if (url.endsWith('/download') && req.method() === 'POST') {
        const body = JSON.parse(req.postData() || '{}');
        const mode = body.mode || 'all';
        sim = { state: mode === 'breeze' ? 'runningBreeze' : 'runningAll' };
        if (mode === 'all') allPolls = 0;
        const data = patchStatus(realStatus, sim);
        await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(data) });
        return;
      }
      if (url.endsWith('/cancel') && req.method() === 'POST') {
        sim = { state: 'cancelled' };
        const data = patchStatus(realStatus, sim);
        await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(data) });
        return;
      }
      await route.continue();
    });

    await step('轻量版无模型启动：自动切换系统语音 + API 识别并快速就绪', async () => {
      await page.waitForSelector('.empty-state', { timeout: 45000 });
      assert.equal(await page.title(), '语聊');
      await page.waitForFunction(
        () => (document.querySelector('.engine-pill-text')?.textContent || '').includes('就绪'),
        null,
        { timeout: 20000 },
      );
      const pill = await page.locator('.engine-pill-text').innerText();
      assert.match(pill, /就绪/);
      // Config on disk must have been switched away from unavailable local engines.
      const cfg = JSON.parse(fs.readFileSync(path.join(dataDir, 'config.json'), 'utf8'));
      assert.equal(cfg.tts_engine, 'system');
      assert.equal(cfg.stt_engine, 'api');
      // Lite model dirs were seeded with preset voices and contain no multi-GB weights.
      assert.ok(fs.existsSync(path.join(modelsRoot, 'breeze', 'preset-voices')));
      assert.equal(fs.existsSync(path.join(modelsRoot, 'models', 'breeze-tts-2-q8_0.gguf')), false);
      // Health API reports optional local models state.
      const health = await page.evaluate(async (base) => {
        const info = await window.voiceChat.getBackendInfo();
        const res = await fetch(`${base}/health`, { headers: { 'X-App-Token': info.token } });
        return res.json();
      }, baseUrl);
      assert.equal(health.engine.tts_mode, 'system');
      assert.equal(health.engine.asr_mode, 'api');
      assert.equal(health.engine.ready, true);
      assert.equal(health.engine.local_models.optional, true);
      assert.equal(health.engine.local_models.all, false);
      const modelStatus = await page.evaluate(async (base) => {
        const info = await window.voiceChat.getBackendInfo();
        const res = await fetch(`${base}/api/models/local/status`, { headers: { 'X-App-Token': info.token } });
        return res.json();
      }, baseUrl);
      assert.equal(modelStatus.bundled, false);
      assert.equal(modelStatus.installed.all, false);
      assert.equal(modelStatus.components.length, 3);
    });

    let pageRef = page;
    await step('语音设置：轻量版本地模型卡片（未安装、三个组件、一键下载按钮）', async () => {
      await page.locator('.foot-btn').click();
      await page.waitForSelector('.settings-modal', { timeout: 5000 });
      await page.locator('.settings-tab', { hasText: '语音' }).click();
      await page.waitForSelector('[data-testid="local-models-section"]', { timeout: 5000 });
      await page.waitForSelector('[data-testid="local-models-component-sensevoice"]', { timeout: 5000 });
      const section = page.locator('[data-testid="local-models-section"]');
      assert.equal(await section.getAttribute('data-bundled'), 'false');
      assert.equal(await section.getAttribute('data-installed-all'), 'false');
      assert.match(await page.locator('[data-testid="local-models-badge"]').innerText(), /未安装/);
      assert.equal(await page.locator('.local-models-comp').count(), 3);
      assert.match(await page.locator('[data-testid="local-models-component-state-breeze_model"]').innerText(), /未安装/);
      assert.equal(await page.locator('[data-testid="local-models-download-all"]').isVisible(), true);
      assert.equal(await page.locator('[data-testid="local-models-download-breeze"]').isVisible(), true);
      assert.equal(await page.locator('[data-testid="local-models-download-sensevoice"]').isVisible(), true);
      assert.equal(await page.locator('[data-testid="local-models-download-all"]').isDisabled(), false);
      // Lite hint and lightweight preset: system TTS + API ASR.
      assert.match(await page.locator('[data-testid="lite-speech-hint"]').innerText(), /轻量版/);
      assert.equal(await page.locator('[data-testid="tts-engine-system"]').getAttribute('aria-checked'), 'true');
      assert.equal(await page.locator('[data-testid="stt-engine-api"]').getAttribute('aria-checked'), 'true');
      await page.locator('[data-testid="lightweight-preset-btn"]').click();
      assert.equal(await page.locator('[data-testid="tts-engine-system"]').getAttribute('aria-checked'), 'true');
      assert.equal(await page.locator('[data-testid="stt-engine-api"]').getAttribute('aria-checked'), 'true');
      await page.screenshot({ path: path.join(shotDir, 'lite-01-models-card.png') });
    });

    await step('一键下载 Breeze：进度（百分比/速度/阶段）、取消并保留断点', async () => {
      await page.locator('[data-testid="local-models-download-breeze"]').click();
      await page.waitForSelector('[data-testid="local-models-progress"]', { timeout: 5000 });
      await page.waitForFunction(
        () => /3[78]%/.test(document.querySelector('[data-testid="local-models-percent"]')?.textContent || ''),
        null,
        { timeout: 6000 },
      );
      const progressText = await page.locator('[data-testid="local-models-progress"]').innerText();
      assert.match(progressText, /3[78]%/);
      assert.match(progressText, /MB\/s/);
      assert.match(progressText, /正在下载 Breeze TTS 2/);
      assert.match(progressText, /Breeze TTS 2 权重/);
      assert.match(await page.locator('[data-testid="local-models-badge"]').innerText(), /部署中/);
      assert.equal(await page.locator('[data-testid="local-models-cancel"]').isVisible(), true);
      await page.screenshot({ path: path.join(shotDir, 'lite-02-download-progress.png') });

      await page.locator('[data-testid="local-models-cancel"]').click();
      await page.waitForSelector('[data-testid="local-models-result"][data-state="cancelled"]', { timeout: 5000 });
      const result = await page.locator('[data-testid="local-models-result"]').innerText();
      assert.match(result, /已取消下载/);
      await page.waitForSelector('[data-testid="local-models-download-all"]', { timeout: 5000 });
      assert.equal(await page.locator('[data-testid="local-models-download-all"]').isVisible(), true);
    });

    await step('一键下载并部署全部（Breeze TTS 2 + SenseVoice）：完成后自动启用', async () => {
      await page.locator('[data-testid="local-models-download-all"]').click();
      await page.waitForSelector('[data-testid="local-models-progress"]', { timeout: 5000 });
      await page.waitForFunction(
        () => (document.querySelector('[data-testid="local-models-phase"]')?.textContent || '').includes('下载中'),
        null,
        { timeout: 6000 },
      );
      await page.waitForSelector('[data-testid="local-models-result"][data-state="done"]', { timeout: 15000 });
      const result = await page.locator('[data-testid="local-models-result"]').innerText();
      assert.match(result, /已部署完成/);
      assert.equal(await page.locator('[data-testid="local-models-section"]').getAttribute('data-installed-all'), 'true');
      assert.match(await page.locator('[data-testid="local-models-badge"]').innerText(), /已就绪/);
      assert.match(await page.locator('[data-testid="local-models-component-state-sensevoice"]').innerText(), /已安装/);
      for (const id of ['breeze_model', 'breeze_runtime', 'sensevoice']) {
        assert.match(await page.locator(`[data-testid="local-models-component-state-${id}"]`).innerText(), /已安装/);
      }
      assert.equal(await page.locator('[data-testid="local-models-download-breeze"]').isDisabled(), true);
      assert.equal(await page.locator('[data-testid="local-models-download-sensevoice"]').isDisabled(), true);
      await page.waitForFunction(
        () => Array.from(document.querySelectorAll('.toast-text')).some((el) => (el.textContent || '').includes('本地模型已部署完成')),
        null,
        { timeout: 5000 },
      );
      await page.screenshot({ path: path.join(shotDir, 'lite-03-models-done.png') });
    });

    await step('关闭设置后主界面保持就绪（无页面错误）', async () => {
      await page.locator('.modal-close').click();
      await page.waitForSelector('.settings-modal', { state: 'detached', timeout: 4000 });
      assert.match(await page.locator('.engine-pill-text').innerText(), /就绪/);
      await page.screenshot({ path: path.join(shotDir, 'lite-04-main.png') });
      assert.deepEqual(pageErrors, [], `page errors: ${pageErrors.join(' | ')}`);
    });
    void pageRef;
  } catch (err) {
    failed = true;
    if (app) {
      try {
        for (const p of app.windows()) {
          console.log('[debug] url:', p.url());
          console.log('[debug] title:', await p.title());
          console.log('[debug] body:', (await p.locator('body').innerText().catch(() => '')).slice(0, 800));
          await p.screenshot({ path: path.join(shotDir, 'lite-failure.png') }).catch(() => {});
        }
      } catch {}
    }
    try {
      for (const f of ['logs/backend.log', 'backend.log']) {
        const full = path.join(userDataDir, f);
        if (fs.existsSync(full)) console.log(`[debug] ${full}:\n` + fs.readFileSync(full, 'utf8').slice(-2500));
      }
      console.log('[debug] userDataDir files:', fs.existsSync(userDataDir) ? fs.readdirSync(userDataDir).join(', ') : 'missing');
      for (const sub of ['logs']) {
        const dir = path.join(userDataDir, sub);
        if (fs.existsSync(dir)) console.log(`[debug] ${dir}:`, fs.readdirSync(dir).join(', '));
      }
    } catch {}
    console.log('[debug] tmp kept:', tmp);
    throw err;
  } finally {
    if (app) {
      try {
        await app.close();
      } catch {
        // ignore
      }
    }
    if (!failed) {
      try {
        fs.rmSync(tmp, { recursive: true, force: true });
      } catch {
        // ignore
      }
    }
  }
  console.log(`\nLITE E2E PASSED: ${passed} steps`);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
