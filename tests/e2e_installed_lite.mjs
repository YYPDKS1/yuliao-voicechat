// Installed Lite-edition E2E: packaged app without bundled models, light speech defaults,
// one-click model download UI and post-install interactions.
import { _electron as electron } from 'playwright-core';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const pkg = JSON.parse(fs.readFileSync(path.join(root, 'package.json'), 'utf8'));
const installedExe = process.env.VOICECHAT_INSTALLED_EXE || path.join(root, 'build', 'installed-2.10.0-lite', 'VoiceChat.exe');
const shotDir = path.join(root, 'screenshots');
fs.mkdirSync(shotDir, { recursive: true });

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

const TOTAL_SIZE = 3_804_777_524;
const BREEZE_SIZE = 3_641_774_641;
const nowSec = () => Math.floor(Date.now() / 1000);
function makeJob(mode, patch = {}) {
  return {
    state: 'running',
    mode,
    include_asr: mode === 'all',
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
  if (sim.state === 'idle') {
    data.job = null;
    data.running = false;
    return data;
  }
  if (sim.state === 'runningBreeze') {
    data.job = makeJob('breeze', { overall_percent: 37.5, percent: 37.5, downloaded: 1_365_665_490, eta_sec: 95 });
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

async function main() {
  if (!fs.existsSync(installedExe)) throw new Error(`installed lite exe not found: ${installedExe}`);
  console.log('installed lite exe:', installedExe);
  const appDir = path.dirname(installedExe);
  assert.ok(fs.existsSync(path.join(appDir, 'resources', 'lite.flag')), 'lite.flag missing in installed lite resources');
  assert.equal(fs.existsSync(path.join(appDir, 'resources', 'models')), false, 'lite install should not contain resources/models');
  assert.equal(fs.existsSync(path.join(appDir, 'resources', 'breeze', 'breeze-server.exe')), false);

  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'vc-installed-lite-'));
  const dataDir = path.join(tmp, 'data');
  const userDataDir = path.join(tmp, 'userData');
  const modelsRoot = path.join(tmp, 'local-models');
  fs.mkdirSync(dataDir, { recursive: true });
  fs.mkdirSync(userDataDir, { recursive: true });
  fs.writeFileSync(
    path.join(dataDir, 'config.json'),
    JSON.stringify(
      {
        api_key: 'sk-installed-lite-key-4321',
        provider: 'deepseek',
        protocol: 'openai',
        base_url: 'http://127.0.0.1:17999',
        model: 'deepseek-flash',
        thinking: false,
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

  let app;
  let failed = false;
  try {
    const env = {
      ...process.env,
      VOICECHAT_USER_DATA_DIR: userDataDir,
      VOICECHAT_DATA_DIR: dataDir,
      VOICECHAT_LOCAL_MODELS_DIR: modelsRoot,
      VOICECHAT_ALLOW_MULTI: '1',
    };
    delete env.VOICECHAT_LITE;
    delete env.VOICECHAT_MODELS_DIR;
    delete env.VOICECHAT_BREEZE_DIR;
    delete env.VOICECHAT_FAKE_AUDIO;

    app = await electron.launch({ executablePath: installedExe, args: [], env, timeout: 90000 });
    const page = await app.firstWindow({ timeout: 45000 });
    const pageErrors = [];
    page.on('pageerror', (err) => pageErrors.push(err.message));
    page.on('console', (msg) => {
      if (msg.type() === 'error') {
        pageErrors.push(msg.text());
        console.log('  [console.error]', msg.text());
      }
    });

    let sim = { state: 'idle' };
    let realStatus = null;
    let allPolls = 0;
    const baseUrl = await page.evaluate(async () => (await window.voiceChat.getBackendInfo()).baseUrl);
    let infoSnapshot = null;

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
        await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(patchStatus(realStatus, sim)) });
        return;
      }
      if (url.endsWith('/cancel') && req.method() === 'POST') {
        sim = { state: 'cancelled' };
        await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(patchStatus(realStatus, sim)) });
        return;
      }
      await route.continue();
    });

    await step('安装版轻量版启动：打包后端 + 无模型快速就绪（自动切换系统语音与 API 识别）', async () => {
      await page.waitForSelector('.empty-state', { timeout: 60000 });
      const info = await page.evaluate(() => window.voiceChat.getBackendInfo());
      infoSnapshot = info;
      console.log('  backend info:', JSON.stringify({ ok: info.ok, isPackaged: info.isPackaged, liteMode: info.liteMode, appVersion: info.appVersion }));
      assert.equal(info.ok, true);
      assert.equal(info.isPackaged, true);
      assert.equal(info.liteMode, true);
      assert.equal(info.appVersion, pkg.version);
      const shortcutOk = await app.evaluate(({ globalShortcut }) => globalShortcut.isRegistered('Control+Alt+Escape'));
      assert.equal(shortcutOk, true, 'global emergency shortcut Ctrl+Alt+Esc should be registered');
      await page.waitForFunction(
        () => (document.querySelector('.engine-pill-text')?.textContent || '').includes('就绪'),
        null,
        { timeout: 30000 },
      );
      const cfg = JSON.parse(fs.readFileSync(path.join(dataDir, 'config.json'), 'utf8'));
      assert.equal(cfg.tts_engine, 'system');
      assert.equal(cfg.stt_engine, 'api');
      // Bundled preset voices are seeded into the user's lite model folder.
      const voiceDir = path.join(modelsRoot, 'breeze', 'preset-voices');
      assert.ok(fs.existsSync(voiceDir), 'preset-voices should be seeded in lite mode');
      const voiceCount = fs.readdirSync(voiceDir).filter((n) => n.endsWith('.breeze')).length;
      assert.ok(voiceCount >= 10, `expected preset voices copied, got ${voiceCount}`);
      assert.equal(fs.existsSync(path.join(modelsRoot, 'models', 'breeze-tts-2-q8_0.gguf')), false);
      const health = await page.evaluate(async () => {
        const info = await window.voiceChat.getBackendInfo();
        const res = await fetch(`${info.baseUrl}/health`, { headers: { 'X-App-Token': info.token } });
        return res.json();
      });
      assert.equal(health.version, pkg.version);
      assert.equal(health.engine.ready, true);
      assert.equal(health.engine.tts_mode, 'system');
      assert.equal(health.engine.asr_mode, 'api');
      assert.equal(health.engine.local_models.optional, true);
      assert.equal(health.engine.local_models.all, false);
      // Lite-mode empty state copy reflects the light engines instead of claiming local offline models.
      const emptyText = await page.locator('.empty-state').innerText();
      assert.match(emptyText, /Windows 系统语音/);
      assert.match(emptyText, /API 语音识别/);
      assert.doesNotMatch(emptyText, /语音识别与朗读全部在本机离线完成/);
      await page.screenshot({ path: path.join(shotDir, 'installed-lite-01-empty.png') });
      console.log('  screenshot: installed-lite-01-empty.png');
    });

    await step('语音设置：本地模型卡片（未安装/三个组件/一键下载）+ 轻量语音提示', async () => {
      await page.locator('.foot-btn').click();
      await page.waitForSelector('.settings-modal', { timeout: 5000 });
      await page.locator('.settings-tab', { hasText: '语音' }).click();
      await page.waitForSelector('[data-testid="local-models-component-sensevoice"]', { timeout: 6000 });
      const section = page.locator('[data-testid="local-models-section"]');
      assert.equal(await section.getAttribute('data-bundled'), 'false');
      assert.equal(await section.getAttribute('data-installed-all'), 'false');
      assert.match(await page.locator('[data-testid="local-models-badge"]').innerText(), /未安装/);
      assert.equal(await page.locator('.local-models-comp').count(), 3);
      assert.equal(await page.locator('[data-testid="local-models-download-all"]').isVisible(), true);
      assert.equal(await page.locator('[data-testid="local-models-download-breeze"]').isVisible(), true);
      assert.equal(await page.locator('[data-testid="local-models-download-sensevoice"]').isVisible(), true);
      assert.match(await page.locator('[data-testid="lite-speech-hint"]').innerText(), /轻量版/);
      assert.equal(await page.locator('[data-testid="tts-engine-system"]').getAttribute('aria-checked'), 'true');
      assert.equal(await page.locator('[data-testid="stt-engine-api"]').getAttribute('aria-checked'), 'true');
      await page.locator('[data-testid="lightweight-preset-btn"]').click();
      assert.equal(await page.locator('[data-testid="tts-engine-system"]').getAttribute('aria-checked'), 'true');
      assert.equal(await page.locator('[data-testid="stt-engine-api"]').getAttribute('aria-checked'), 'true');
      await page.screenshot({ path: path.join(shotDir, 'installed-lite-02-models-card.png') });
      console.log('  screenshot: installed-lite-02-models-card.png');
    });

    await step('一键下载 Breeze：进度展示与取消（保留断点）', async () => {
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
      await page.screenshot({ path: path.join(shotDir, 'installed-lite-03-progress.png') });
      console.log('  screenshot: installed-lite-03-progress.png');
      await page.locator('[data-testid="local-models-cancel"]').click();
      await page.waitForSelector('[data-testid="local-models-result"][data-state="cancelled"]', { timeout: 5000 });
      await page.waitForSelector('[data-testid="local-models-download-all"]', { timeout: 5000 });
    });

    await step('一键下载并部署全部（Breeze TTS 2 + SenseVoice）：完成并自动启用', async () => {
      await page.locator('[data-testid="local-models-download-all"]').click();
      await page.waitForSelector('[data-testid="local-models-progress"]', { timeout: 5000 });
      await page.waitForSelector('[data-testid="local-models-result"][data-state="done"]', { timeout: 15000 });
      assert.equal(await page.locator('[data-testid="local-models-section"]').getAttribute('data-installed-all'), 'true');
      assert.match(await page.locator('[data-testid="local-models-badge"]').innerText(), /已就绪/);
      for (const id of ['breeze_model', 'breeze_runtime', 'sensevoice']) {
        assert.match(await page.locator(`[data-testid="local-models-component-state-${id}"]`).innerText(), /已安装/);
      }
      await page.waitForFunction(
        () => Array.from(document.querySelectorAll('.toast-text')).some((el) => (el.textContent || '').includes('本地模型已部署完成')),
        null,
        { timeout: 5000 },
      );
      await page.screenshot({ path: path.join(shotDir, 'installed-lite-04-done.png') });
      console.log('  screenshot: installed-lite-04-done.png');
    });

    await step('关闭设置回到主界面：轻量语音提示与无页面错误', async () => {
      await page.locator('.modal-close').click();
      await page.waitForSelector('.settings-modal', { state: 'detached', timeout: 4000 });
      assert.match(await page.locator('.engine-pill-text').innerText(), /就绪/);
      assert.match(await page.locator('.composer-hint').innerText(), /API 语音识别 \+ Windows 系统语音/);
      await page.screenshot({ path: path.join(shotDir, 'installed-lite-05-main.png') });
      assert.deepEqual(pageErrors, [], `page errors: ${pageErrors.join(' | ')}`);
      void infoSnapshot;
    });
  } catch (err) {
    failed = true;
    if (app) {
      try {
        for (const p of app.windows()) {
          console.log('[debug] body:', (await p.locator('body').innerText().catch(() => '')).slice(0, 800));
          await p.screenshot({ path: path.join(shotDir, 'installed-lite-failure.png') }).catch(() => {});
        }
      } catch {}
    }
    const logPath = path.join(userDataDir, 'logs', 'backend.log');
    if (fs.existsSync(logPath)) console.log('[debug] backend log tail:\n' + fs.readFileSync(logPath, 'utf8').slice(-2000));
    throw err;
  } finally {
    if (app) {
      try {
        await app.close();
      } catch {}
    }
    if (!failed) {
      try {
        fs.rmSync(tmp, { recursive: true, force: true });
      } catch {}
    }
  }
  console.log(`\nINSTALLED LITE E2E PASSED: ${passed} steps`);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
