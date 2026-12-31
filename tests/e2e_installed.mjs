// Installed-build smoke test: launches the NSIS-installed VoiceChat.exe (packaged backend + bundled models)
// and drives a text chat with local TTS plus a voice turn with fake microphone input.

import { _electron as electron } from 'playwright-core';
import assert from 'node:assert/strict';
import { execFileSync, spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const pkg = JSON.parse(fs.readFileSync(path.join(root, 'package.json'), 'utf8'));
const python = path.join(root, '.venv', 'Scripts', 'python.exe');
const installedExe = process.env.VOICECHAT_INSTALLED_EXE || path.join(root, 'build', 'installed-test', 'VoiceChat.exe');
const mockPort = 17996;
const shotDir = path.join(root, 'screenshots');
fs.mkdirSync(shotDir, { recursive: true });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let mock;
let app;
let passed = 0;
let calcBefore = new Set();

function listPids(imageName) {
  try {
    const out = execFileSync('tasklist', ['/FI', `IMAGENAME eq ${imageName}`, '/FO', 'CSV', '/NH'], {
      encoding: 'utf8',
      windowsHide: true,
    });
    const pids = new Set();
    for (const line of out.split(/\r?\n/)) {
      const m = line.match(/^"([^"]+)","(\d+)"/);
      if (m && m[1].toLowerCase() === imageName.toLowerCase()) pids.add(Number(m[2]));
    }
    return pids;
  } catch {
    return new Set();
  }
}

function snapshotCalc() {
  return new Set([...listPids('CalculatorApp.exe'), ...listPids('calc.exe')]);
}

async function waitHttp(url, timeoutMs = 15000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      if ((await fetch(url)).ok) return true;
    } catch {}
    await sleep(150);
  }
  return false;
}

function makePaddedMicWav(src, dst, padSeconds = 2.2) {
  const buf = fs.readFileSync(src);
  let offset = 12;
  let dataOffset = -1;
  let dataSize = 0;
  while (offset + 8 <= buf.length) {
    const id = buf.toString('ascii', offset, offset + 4);
    const size = buf.readUInt32LE(offset + 4);
    if (id === 'data') {
      dataOffset = offset + 8;
      dataSize = size;
      break;
    }
    offset += 8 + size + (size % 2);
  }
  if (dataOffset < 0) throw new Error('WAV data chunk not found');
  const channels = buf.readUInt16LE(22);
  const sampleRate = buf.readUInt32LE(24);
  const bits = buf.readUInt16LE(34);
  const bytesPerSec = sampleRate * channels * (bits / 8);
  const data = buf.subarray(dataOffset, dataOffset + dataSize);
  const silence = Buffer.alloc(Math.floor(bytesPerSec * padSeconds));
  const header = Buffer.from(buf.subarray(0, dataOffset));
  const newDataSize = data.length + silence.length;
  header.writeUInt32LE(dataOffset - 8 + newDataSize, 4);
  header.writeUInt32LE(newDataSize, dataOffset - 4);
  fs.writeFileSync(dst, Buffer.concat([header, data, silence]));
}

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

async function main() {
  if (!fs.existsSync(installedExe)) throw new Error(`installed exe not found: ${installedExe}`);
  console.log('installed exe:', installedExe);

  mock = spawn(python, ['-u', path.join(root, 'tools', 'mock_deepseek.py'), '--port', String(mockPort)], {
    cwd: root,
    windowsHide: true,
    stdio: 'ignore',
  });
  if (!(await waitHttp(`http://127.0.0.1:${mockPort}/health`))) throw new Error('mock server failed to start');

  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'vc-installed-'));
  const dataDir = path.join(tmp, 'data');
  const userDataDir = path.join(tmp, 'userData');
  fs.mkdirSync(dataDir, { recursive: true });
  fs.mkdirSync(userDataDir, { recursive: true });
  fs.writeFileSync(
    path.join(dataDir, 'config.json'),
    JSON.stringify(
      {
        api_key: 'sk-installed-test-key-4321',
        provider: 'deepseek',
        protocol: 'openai',
        base_url: `http://127.0.0.1:${mockPort}`,
        model: 'deepseek-flash',
        thinking: false,
        reasoning_effort: 'high',
        temperature: 0.7,
        voice_id: 'zf_008',
        voice_speed: 1.0,
        voice_instruction: '',
        voice_style: 'natural',
        auto_speak: true,
        auto_send: true,
        auto_stop: true,
        asr_language: 'auto',
        call_barge_in: false,
      },
      null,
      2,
    ),
  );
  const fakeMic = path.join(tmp, 'fake-mic.wav');
  makePaddedMicWav(
    path.join(root, 'backend', 'models', 'sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17', 'test_wavs', 'zh.wav'),
    fakeMic,
    2.2,
  );

  calcBefore = snapshotCalc();
  app = await electron.launch({
    executablePath: installedExe,
    args: [],
    env: {
      ...process.env,
      VOICECHAT_USER_DATA_DIR: userDataDir,
      VOICECHAT_DATA_DIR: dataDir,
      VOICECHAT_ALLOW_MULTI: '1',
      VOICECHAT_FAKE_AUDIO: fakeMic,
    },
    timeout: 90000,
  });
  const page = await app.firstWindow({ timeout: 45000 });
  const consoleErrors = [];
  page.on('pageerror', (err) => {
    consoleErrors.push(err.message);
    console.log('  [pageerror]', err.message);
  });
  page.on('console', (msg) => {
    if (msg.type() === 'error') {
      consoleErrors.push(msg.text());
      console.log('  [console.error]', msg.text());
    }
  });

  await step('安装版启动：打包后端 + 内置模型就绪', async () => {
    await page.waitForSelector('.composer-input', { timeout: 60000 });
    const info = await page.evaluate(() => window.voiceChat.getBackendInfo());
    console.log('  backend info:', JSON.stringify({ ok: info.ok, isPackaged: info.isPackaged, appVersion: info.appVersion, logPath: info.logPath }));
    assert.equal(info.ok, true);
    assert.equal(info.isPackaged, true);
    assert.equal(info.appVersion, pkg.version);
    assert.match(info.baseUrl, /^http:\/\/127\.0\.0\.1:\d+$/);
    const shortcutOk = await app.evaluate(({ globalShortcut }) => globalShortcut.isRegistered('Control+Alt+Escape'));
    assert.equal(shortcutOk, true, 'global emergency shortcut Ctrl+Alt+Esc should be registered');
    await page.waitForFunction(
      () => (document.querySelector('.engine-pill-text')?.textContent || '').includes('就绪'),
      null,
      { timeout: 150000 },
    );
    assert.equal(await page.locator('.engine-pill').getAttribute('aria-label'), null);
    assert.match(await page.locator('.engine-pill-text').innerText(), /就绪/);
    await sleep(400);
    await page.screenshot({ path: path.join(shotDir, 'installed-01-empty.png') });
    console.log('  screenshot: installed-01-empty.png');
  });

  await step('安装版文本对话 + 自动本地朗读', async () => {
    const before = await page.locator('.msg-user-bubble').count();
    await page.locator('.composer-input').fill('请简短回答');
    await page.locator('.composer-input').press('Enter');
    await page.waitForFunction((n) => document.querySelectorAll('.msg-user-bubble').length > n, before, { timeout: 10000 });
    await page.waitForFunction(
      () => (document.querySelector('.msg-assistant .markdown-body')?.textContent || '').includes('简短回复'),
      null,
      { timeout: 15000 },
    );
    await page.waitForFunction(() => !document.querySelector('.send-btn.stop-btn'), null, { timeout: 15000 });
    // Auto-read should start synthesizing/playing, then return to idle.
    await page.waitForSelector('.msg-action-btn.active', { timeout: 15000 });
    console.log('  auto-read started:', JSON.stringify((await page.locator('.msg-action-btn.active').innerText()).trim()));
    await page.waitForFunction(() => document.querySelectorAll('.msg-action-btn.active').length === 0, null, { timeout: 30000 });
    assert.equal(await page.locator('.msg-assistant .msg-action-btn').filter({ hasText: /^朗读$/ }).count(), 1);
    await page.screenshot({ path: path.join(shotDir, 'installed-02-chat.png') });
    console.log('  screenshot: installed-02-chat.png');
  });

  await step('安装版关闭自动朗读并完成语音输入全链路', async () => {
    await page.locator('.tool-toggle').click();
    await page.waitForFunction(() => document.querySelector('.tool-toggle')?.getAttribute('aria-pressed') === 'false', null, {
      timeout: 5000,
    });
    const beforeUsers = await page.locator('.msg-user-bubble').count();
    const beforeAssistants = await page.locator('.msg-assistant').count();
    await page.locator('.mic-btn').click();
    await page.waitForSelector('.recorder-panel.recorder-recording', { timeout: 8000 });
    let autoStopped = true;
    try {
      await page.waitForSelector('.recorder-panel', { state: 'detached', timeout: 20000 });
    } catch {
      autoStopped = false;
    }
    if (!autoStopped) {
      await page.locator('.rec-btn-finish').click();
      await page.waitForSelector('.recorder-panel', { state: 'detached', timeout: 20000 });
    }
    await page.waitForFunction((n) => document.querySelectorAll('.msg-user-bubble').length > n, beforeUsers, { timeout: 15000 });
    const recognized = (await page.locator('.msg-user-bubble').last().innerText()).trim();
    console.log('  ASR recognized:', JSON.stringify(recognized));
    assert.ok(recognized.length >= 4, recognized);
    await page.waitForFunction(
      (n) => {
        const items = document.querySelectorAll('.msg-assistant');
        if (items.length <= n) return false;
        const el = items[items.length - 1].querySelector('.markdown-body');
        return (el?.textContent || '').includes('完整的语音链路测试');
      },
      beforeAssistants,
      { timeout: 20000 },
    );
    await page.waitForFunction(() => !document.querySelector('.send-btn.stop-btn'), null, { timeout: 20000 });
    assert.equal((await page.locator('.msg-assistant').last().locator('.msg-tag').innerText()).trim(), '语音提问');
    await sleep(300);
    await page.screenshot({ path: path.join(shotDir, 'installed-03-voice.png') });
    console.log('  screenshot: installed-03-voice.png');
  });

  await step('安装版沉浸式语音通话：接听、自动朗读与挂断', async () => {
    // auto-speak is off here — call mode speaks regardless.
    await page.locator('.call-btn').click();
    await page.waitForSelector('.voice-call[data-phase="listening"]', { timeout: 20000 });
    assert.equal(await page.locator('.voice-call').getAttribute('data-barge-in'), 'off');
    await page.waitForSelector('.voice-call[data-phase="speaking"]', { timeout: 40000 });
    await page.waitForFunction(
      () => document.querySelector('.voice-call')?.getAttribute('data-speech-phase') === 'playing',
      null,
      { timeout: 15000 },
    );
    assert.match(await page.locator('.voice-call-assistant').innerText(), /完整的语音链路测试/);
    await sleep(500);
    await page.screenshot({ path: path.join(shotDir, 'installed-04-call.png') });
    console.log('  screenshot: installed-04-call.png');
    await page.locator('.voice-call-hangup').click();
    await page.waitForSelector('.voice-call', { state: 'detached', timeout: 5000 });
    assert.equal(await page.locator('.msg-action-btn.active').count(), 0);
  });

  await step('安装版电脑模式：确认弹窗、看屏幕、操作电脑与步骤面板', async () => {
    const btn = page.locator('.computer-btn');
    await btn.waitFor({ timeout: 10000 });
    assert.equal(await btn.getAttribute('aria-pressed'), 'false');
    await btn.click();
    await page.waitForSelector('.computer-dialog', { timeout: 4000 });
    assert.match(await page.locator('.computer-dialog').innerText(), /电脑模式/);
    await page.screenshot({ path: path.join(shotDir, 'installed-05-computer-dialog.png') });
    await page.locator('.computer-dialog-confirm').click();
    await page.waitForSelector('.computer-banner', { timeout: 4000 });
    assert.equal(await btn.getAttribute('aria-pressed'), 'true');
    await page.locator('.composer-input').fill('打开计算器并输入语聊电脑模式测试');
    await page.locator('.composer-input').press('Enter');
    await page.waitForSelector('.computer-dock', { timeout: 15000 });
    await page.waitForFunction(
      () => (document.querySelector('.computer-dock-shot img')?.getAttribute('src') || '').startsWith('data:image/jpeg;base64,'),
      null,
      { timeout: 10000 },
    );
    await page.screenshot({ path: path.join(shotDir, 'installed-06-computer-running.png') });
    await page.waitForFunction(
      () => {
        const els = document.querySelectorAll('.msg-assistant .markdown-body');
        const el = els[els.length - 1];
        return (el?.textContent || '').includes('电脑模式测试完成');
      },
      null,
      { timeout: 40000 },
    );
    await page.waitForFunction(() => !document.querySelector('.send-btn.stop-btn'), null, { timeout: 30000 });
    const last = page.locator('.msg-assistant').last();
    await last.locator('.computer-steps').waitFor({ timeout: 5000 });
    const stepsText = await last.locator('.computer-steps').innerText();
    console.log('  installed computer steps:', JSON.stringify(stepsText));
    assert.match(stepsText, /电脑操作/);
    assert.match(stepsText, /打开 calc/);
    assert.match(stepsText, /输入文字/);
    assert.equal(await last.locator('.computer-step.is-done').count(), 2);
    assert.equal(await last.locator('.computer-step.is-error').count(), 0);
    await page.waitForSelector('.computer-dock', { state: 'detached', timeout: 5000 });
    await sleep(250);
    await page.screenshot({ path: path.join(shotDir, 'installed-07-computer-done.png') });
    const stats = await (await fetch(`http://127.0.0.1:${mockPort}/stats`)).json();
    const compReqs = stats.requests.filter((r) => r.has_tools && r.computer_prompt);
    assert.equal(compReqs.length, 3, 'expected 3 computer-mode model rounds');
    assert.deepEqual(compReqs.map((r) => r.image_count), [1, 2, 2]);
    await sleep(500);
    const newCalc = [...snapshotCalc()].filter((p) => !calcBefore.has(p));
    console.log('  installed new calculator pids:', newCalc);
    assert.ok(newCalc.length > 0, 'installed computer mode should launch Calculator');
    await btn.click();
    await page.waitForSelector('.computer-banner', { state: 'detached', timeout: 3000 });
  });

  await step('安装版电脑模式多鼠标并发：4 路虚拟子鼠标、桌面浮层与 40 路上限', async () => {
    await page.locator('.new-chat-btn').click();
    await page.waitForSelector('.empty-state', { timeout: 5000 });
    const btn = page.locator('.computer-btn');
    await btn.click();
    await page.waitForSelector('.computer-dialog', { timeout: 4000 });
    assert.match(await page.locator('.computer-dialog').innerText(), /40 路鼠标并发/);
    await page.locator('.computer-dialog-confirm').click();
    await page.waitForSelector('.computer-dialog', { state: 'detached', timeout: 4000 });
    await page.waitForSelector('.computer-banner', { timeout: 3000 });
    await page.locator('.composer-input').fill('多鼠标并发测试');
    await page.locator('.composer-input').press('Enter');
    await page.waitForSelector('.computer-dock', { timeout: 15000 });
    await page.waitForFunction(() => document.querySelectorAll('.computer-dock-mouse.sub').length === 4, null, { timeout: 15000 });
    const dockText = await page.locator('.computer-dock').innerText();
    console.log('  installed multi-mouse dock:', JSON.stringify(dockText));
    assert.match(dockText, /主 1 \+ 子 4/);
    assert.match(dockText, /40 路/);
    assert.equal(await page.locator('.computer-dock-mouse.main').count(), 1);
    await page.screenshot({ path: path.join(shotDir, 'installed-08-multi-mouse.png') });
    console.log('  screenshot: installed-08-multi-mouse.png');
    let overlay = null;
    for (let attempt = 0; attempt < 30; attempt += 1) {
      overlay = await app.evaluate(async ({ BrowserWindow }) => {
        const win = BrowserWindow.getAllWindows().find((w) => {
          try {
            return w.webContents.getURL().includes('mouse-overlay.html');
          } catch {
            return false;
          }
        });
        if (!win) return null;
        try {
          const info = await win.webContents.executeJavaScript(
            '({ count: document.querySelectorAll(".ptr").length, labels: Array.from(document.querySelectorAll(".ptr .tag")).map((n) => n.textContent) })',
          );
          return { ...info, visible: win.isVisible(), alwaysOnTop: win.isAlwaysOnTop(), focusable: win.isFocusable() };
        } catch (err) {
          return { error: String(err) };
        }
      });
      if (overlay && overlay.count === 4) break;
      await sleep(120);
    }
    console.log('  installed desktop mouse overlay:', JSON.stringify(overlay));
    assert.ok(overlay && !overlay.error, `mouse overlay missing: ${JSON.stringify(overlay)}`);
    assert.equal(overlay.count, 4);
    assert.deepEqual(overlay.labels.slice().sort(), ['子1', '子2', '子3', '子4'].sort());
    assert.equal(overlay.visible, true);
    assert.equal(overlay.alwaysOnTop, true);
    assert.equal(overlay.focusable, false);

    await page.waitForFunction(
      () => {
        const els = document.querySelectorAll('.msg-assistant .markdown-body');
        const el = els[els.length - 1];
        return (el?.textContent || '').includes('多鼠标并发完成');
      },
      null,
      { timeout: 40000 },
    );
    await page.waitForFunction(() => !document.querySelector('.send-btn.stop-btn'), null, { timeout: 30000 });
    const last = page.locator('.msg-assistant').last();
    await last.locator('.computer-steps').waitFor({ timeout: 5000 });
    const stepsText = await last.locator('.computer-steps').innerText();
    console.log('  installed multi-mouse steps:', JSON.stringify(stepsText));
    assert.match(stepsText, /多鼠标并发/);
    assert.match(stepsText, /4 路/);
    assert.match(stepsText, /查看鼠标通道/);
    assert.equal(await last.locator('.computer-step.is-done').count(), 2);
    assert.equal(await last.locator('.computer-step.is-error').count(), 0);
    await page.waitForSelector('.computer-dock', { state: 'detached', timeout: 5000 });
    await btn.click();
    await page.waitForSelector('.computer-banner', { state: 'detached', timeout: 3000 });
  });

  await step('安装版自定义音色：上传参考音频 → 自动识别文本 → 离线克隆、试听、选用并对话', async () => {
    await page.locator('.foot-btn').click();
    await page.waitForSelector('.settings-modal', { timeout: 5000 });
    await page.locator('.settings-tab', { hasText: '语音' }).click();
    await page.waitForSelector('.custom-voice-section', { timeout: 5000 });
    assert.equal(await page.locator('.custom-voice-card').count(), 0);
    await page.locator('#custom-voice-file').setInputFiles(path.join(root, 'tests', 'fixtures', 'reference-zh.wav'));
    await page.waitForFunction(
      () => (document.querySelector('[data-testid="custom-voice-file-meta"]')?.textContent || '').includes('reference-zh.wav'),
      null,
      { timeout: 10000 },
    );
    const fileMeta = await page.locator('[data-testid="custom-voice-file-meta"]').innerText();
    console.log('  installed custom voice file meta:', JSON.stringify(fileMeta));
    assert.match(fileMeta, /5\.[0-9] 秒/);
    await page.locator('#custom-voice-name').fill('安装版专属音色');
    await page.locator('.custom-voice-create-btn').click();
    await page.waitForSelector('.custom-voice-card', { timeout: 60000 });
    const card = page.locator('.custom-voice-card').first();
    const cardText = await card.innerText();
    console.log('  installed custom voice card:', JSON.stringify(cardText));
    assert.match(cardText, /安装版专属音色/);
    assert.match(cardText, /参考克隆/);
    assert.match(cardText, /本地参考克隆 · 5\.[0-9] 秒/);
    assert.match(cardText, /参考文本：.+/);
    assert.equal(await card.getAttribute('aria-checked'), 'true');
    await page.locator('.custom-voice-section').scrollIntoViewIfNeeded();
    await sleep(300);
    await page.screenshot({ path: path.join(shotDir, 'installed-09-custom-voice.png') });
    console.log('  screenshot: installed-09-custom-voice.png');

    const previewBtn = card.locator('.voice-preview-btn');
    await previewBtn.click();
    await page.waitForFunction(
      () => /停止/.test(document.querySelector('.custom-voice-card .voice-preview-btn')?.textContent || ''),
      null,
      { timeout: 60000 },
    );
    await previewBtn.click();
    await page.waitForFunction(
      () => /试听/.test(document.querySelector('.custom-voice-card .voice-preview-btn')?.textContent || ''),
      null,
      { timeout: 5000 },
    );
    await Promise.all([
      page.waitForResponse((r) => r.url().includes('/api/config') && r.request().method() === 'PUT'),
      page.locator('.settings-foot .btn-primary').click(),
    ]);
    await page.waitForFunction(
      () => Array.from(document.querySelectorAll('.toast-text')).some((el) => (el.textContent || '').includes('设置已保存')),
      null,
      { timeout: 5000 },
    );
    await page.locator('.modal-close-inline').click();
    await page.waitForSelector('.settings-modal', { state: 'detached', timeout: 4000 });

    const info = await page.evaluate(() => window.voiceChat.getBackendInfo());
    const cfgResp = await (await fetch(`${info.baseUrl}/api/config`, { headers: { 'X-App-Token': info.token } })).json();
    const saved = cfgResp.custom_voices?.[0];
    assert.ok(saved && /^custom_[0-9a-f]{10}$/.test(saved.id), `unexpected custom voice: ${JSON.stringify(saved)}`);
    assert.equal(saved.name, '安装版专属音色');
    assert.match(saved.ref_text, /开放时间|早上|下午/);
    assert.equal(cfgResp.config.voice_id, saved.id);
    assert.ok(fs.existsSync(path.join(dataDir, 'voices', 'voices.json')));
    assert.ok(fs.existsSync(path.join(dataDir, 'voices', 'audio', `${saved.id}.wav`)));
    const anchorPath = path.join(process.env.LOCALAPPDATA || '', 'VoiceChat', 'engine', 'breeze-voices', `${saved.id}.breeze`);
    assert.ok(fs.existsSync(anchorPath), `missing Breeze anchor: ${anchorPath}`);

    const before = await page.locator('.msg-user-bubble').count();
    await page.locator('.composer-input').fill('简短地打个招呼');
    await page.locator('.composer-input').press('Enter');
    await page.waitForFunction((n) => document.querySelectorAll('.msg-user-bubble').length > n, before, { timeout: 10000 });
    await page.waitForFunction(
      () => Array.from(document.querySelectorAll('.msg-assistant .markdown-body')).some((el) => (el.textContent || '').includes('好的，这是简短回复。')),
      null,
      { timeout: 15000 },
    );
    await page.waitForFunction(() => !document.querySelector('.send-btn.stop-btn'), null, { timeout: 15000 });
    const lastAssistant = page.locator('.msg-assistant').last();
    await lastAssistant.locator('button[title="朗读这条回复"]').click();
    await page.waitForSelector('.msg-assistant .msg-action-btn.active', { timeout: 30000 });
    assert.match(await lastAssistant.locator('.msg-action-btn.active').innerText(), /合成中|停止朗读/);
    await page.waitForFunction(() => document.querySelectorAll('.msg-action-btn.active').length === 0, null, { timeout: 60000 });
  });

  await step('安装版自定义音色删除与回退：删除后清理音频并恢复默认音色', async () => {
    await page.locator('.foot-btn').click();
    await page.waitForSelector('.settings-modal', { timeout: 5000 });
    await page.locator('.settings-tab', { hasText: '语音' }).click();
    await page.waitForSelector('.custom-voice-card', { timeout: 5000 });
    const card = page.locator('.custom-voice-card').first();
    assert.equal(await card.getAttribute('aria-checked'), 'true');
    await page.locator('.custom-voice-delete-btn').click();
    await page.locator('.custom-voice-confirm-btn').click();
    await page.waitForFunction(() => document.querySelectorAll('.custom-voice-card').length === 0, null, { timeout: 10000 });
    await page.waitForFunction(
      () => Array.from(document.querySelectorAll('.toast-text')).some((el) => (el.textContent || '').includes('已删除自定义音色')),
      null,
      { timeout: 5000 },
    );
    const info = await page.evaluate(() => window.voiceChat.getBackendInfo());
    const cfgResp = await (await fetch(`${info.baseUrl}/api/config`, { headers: { 'X-App-Token': info.token } })).json();
    assert.equal(cfgResp.config.voice_id, 'zf_008');
    assert.equal((cfgResp.custom_voices || []).length, 0);
    const audioDir = path.join(dataDir, 'voices', 'audio');
    assert.equal(fs.existsSync(audioDir) ? fs.readdirSync(audioDir).filter((f) => f.endsWith('.wav')).length : 0, 0);
    await sleep(300);
    await page.screenshot({ path: path.join(shotDir, 'installed-10-custom-voice-deleted.png') });
    console.log('  screenshot: installed-10-custom-voice-deleted.png');
    await page.locator('.modal-close-inline').click();
    await page.waitForSelector('.settings-modal', { state: 'detached', timeout: 4000 });
  });

  await step('安装版全局记忆与自定义人设：创建人设、自动提炼记忆、系统提示词注入与持久化', async () => {
    await page.locator('.new-chat-btn').click();
    await page.waitForSelector('.empty-state', { timeout: 5000 });
    await page.locator('.foot-btn').click();
    await page.waitForSelector('.settings-modal', { timeout: 5000 });
    await page.locator('.settings-tab', { hasText: '人设与记忆' }).click();
    await page.waitForSelector('.persona-card', { timeout: 5000 });
    assert.equal(await page.locator('.persona-card').count(), 5);
    await page.locator('[data-testid="new-persona-btn"]').click();
    await page.locator('#persona-name').fill('安装版人设');
    await page.locator('#persona-tagline').fill('安装版测试专用');
    await page.locator('#persona-prompt').fill('你是安装版测试人设，说话简短直接，称呼用户为朋友。');
    await page.locator('#persona-greeting').fill('安装版人设已就位，想聊点什么？');
    await page.locator('[data-testid="save-persona-btn"]').click();
    await page.waitForFunction(
      () => Array.from(document.querySelectorAll('.persona-card .persona-name')).some((el) => el.textContent === '安装版人设'),
      null,
      { timeout: 10000 },
    );
    const customCard = page.locator('.persona-card').filter({ hasText: '安装版人设' });
    assert.equal(await customCard.getAttribute('aria-checked'), 'true');
    await Promise.all([
      page.waitForResponse((r) => r.url().includes('/api/config') && r.request().method() === 'PUT'),
      page.locator('.settings-foot .btn-primary').click(),
    ]);
    await page.waitForFunction(
      () => Array.from(document.querySelectorAll('.toast-text')).some((el) => (el.textContent || '').includes('设置已保存')),
      null,
      { timeout: 5000 },
    );
    await page.locator('.modal-close-inline').click();
    await page.waitForSelector('.settings-modal', { state: 'detached', timeout: 4000 });

    await page.waitForSelector('[data-testid="empty-persona-chip"]', { timeout: 5000 });
    assert.equal((await page.locator('.empty-hero h1').innerText()).trim(), '安装版人设已就位，想聊点什么？');
    assert.match(await page.locator('.topbar-persona-pill').innerText(), /安装版人设/);

    // Chat triggers background memory extraction + a visible toast and top-bar badge.
    const beforeUsers = await page.locator('.msg-user-bubble').count();
    await page.locator('.composer-input').fill('我叫林舟，最喜欢黑色极简的设计。');
    await page.locator('.composer-input').press('Enter');
    await page.waitForFunction((n) => document.querySelectorAll('.msg-user-bubble').length > n, beforeUsers, { timeout: 10000 });
    await page.waitForFunction(() => !document.querySelector('.send-btn.stop-btn'), null, { timeout: 20000 });
    await page.waitForFunction(
      () => Array.from(document.querySelectorAll('.toast-text')).some((el) => /已记入.*长期记忆/.test(el.textContent || '')),
      null,
      { timeout: 15000 },
    );
    await page.waitForSelector('[data-testid="memory-pill"]', { timeout: 5000 });
    assert.match(await page.locator('[data-testid="memory-pill"]').innerText(), /记忆 2/);

    const info = await page.evaluate(() => window.voiceChat.getBackendInfo());
    const cfgResp = await (await fetch(`${info.baseUrl}/api/config`, { headers: { 'X-App-Token': info.token } })).json();
    assert.match(cfgResp.config.persona_id, /^persona_[0-9a-f]{10}$/);
    assert.equal(cfgResp.personas.find((p) => p.id === cfgResp.config.persona_id)?.name, '安装版人设');
    assert.ok((cfgResp.memories || []).some((m) => m.content === '用户叫林舟' && m.source === 'auto'));
    const soulPath = path.join(dataDir, 'personas', 'SOUL.md');
    const memoryMdPath = path.join(dataDir, 'memory', 'MEMORY.md');
    assert.ok(fs.existsSync(soulPath) && fs.existsSync(memoryMdPath), 'SOUL.md / MEMORY.md should exist');
    assert.match(fs.readFileSync(soulPath, 'utf8'), /安装版人设/);
    assert.match(fs.readFileSync(memoryMdPath, 'utf8'), /用户叫林舟/);

    await page.locator('.foot-btn').click();
    await page.waitForSelector('.settings-modal', { timeout: 5000 });
    await page.locator('.settings-tab', { hasText: '人设与记忆' }).click();
    await page.waitForSelector('.memory-list', { timeout: 5000 });
    await page.locator('.memory-section').scrollIntoViewIfNeeded();
    await sleep(300);
    await page.screenshot({ path: path.join(shotDir, 'installed-11-persona-memory.png') });
    console.log('  screenshot: installed-11-persona-memory.png');
    await page.locator('.modal-close-inline').click();
    await page.waitForSelector('.settings-modal', { state: 'detached', timeout: 4000 });

    // The next turn injects both the active persona and the freshly remembered facts.
    const beforeUsers2 = await page.locator('.msg-user-bubble').count();
    await page.locator('.composer-input').fill('你还记得我叫什么吗？');
    await page.locator('.composer-input').press('Enter');
    await page.waitForFunction((n) => document.querySelectorAll('.msg-user-bubble').length > n, beforeUsers2, { timeout: 10000 });
    await page.waitForFunction(() => !document.querySelector('.send-btn.stop-btn'), null, { timeout: 20000 });
    const stats = await (await fetch(`http://127.0.0.1:${mockPort}/stats`)).json();
    const chatReqs = stats.requests.filter((r) => r.stream && !r.has_tools && !r.memory_extract);
    const personaChat = chatReqs.find((r) => r.last_user.includes('我叫林舟'));
    assert.ok(personaChat, 'first installed persona chat missing');
    assert.equal(personaChat.persona_prompt, true);
    assert.match(personaChat.system_text, /## 当前人设：安装版人设/);
    const memoryChat = [...chatReqs].reverse().find((r) => r.last_user.includes('你还记得我叫什么吗'));
    assert.ok(memoryChat, 'second installed memory chat missing');
    assert.equal(memoryChat.persona_prompt, true);
    assert.equal(memoryChat.memory_prompt, true);
    assert.match(memoryChat.system_text, /## 全局记忆/);
    assert.match(memoryChat.system_text, /用户叫林舟/);
    assert.match(memoryChat.system_text, /用户喜欢黑色极简风格/);

    // Delete the active custom persona → fallback to default; clear all memories.
    await page.locator('.foot-btn').click();
    await page.waitForSelector('.settings-modal', { timeout: 5000 });
    await page.locator('.settings-tab', { hasText: '人设与记忆' }).click();
    await page.waitForSelector('.persona-card', { timeout: 5000 });
    const delCard = page.locator('.persona-card').filter({ hasText: '安装版人设' });
    await delCard.locator('.persona-action-btn.danger').click();
    await delCard.locator('.custom-voice-confirm-btn').click();
    await page.waitForFunction(
      () => !Array.from(document.querySelectorAll('.persona-card .persona-name')).some((el) => el.textContent === '安装版人设'),
      null,
      { timeout: 10000 },
    );
    await page.waitForFunction(
      () => Array.from(document.querySelectorAll('.toast-text')).some((el) => (el.textContent || '').includes('已删除人设')),
      null,
      { timeout: 5000 },
    );
    await page.locator('.memory-clear-btn').click();
    await page.locator('.memory-toolbar .btn-danger').click();
    await page.waitForFunction(() => document.querySelectorAll('.memory-item').length === 0, null, { timeout: 8000 });
    await page.waitForSelector('[data-testid="memory-empty"]', { timeout: 5000 });
    await page.locator('.modal-close-inline').click();
    await page.waitForSelector('.settings-modal', { state: 'detached', timeout: 4000 });
    await page.waitForFunction(() => !document.querySelector('[data-testid="active-persona-pill"]'), null, { timeout: 4000 });
    await page.waitForFunction(() => !document.querySelector('[data-testid="memory-pill"]'), null, { timeout: 4000 });
    const afterResp = await (await fetch(`${info.baseUrl}/api/config`, { headers: { 'X-App-Token': info.token } })).json();
    assert.equal(afterResp.config.persona_id, 'builtin_default');
    assert.equal((afterResp.memories || []).length, 0);
    assert.ok(!fs.readFileSync(soulPath, 'utf8').includes('当前人设：安装版人设'));
    assert.ok(!fs.readFileSync(memoryMdPath, 'utf8').includes('用户叫林舟'));
  });

  await step('安装版联网搜索：DeepSeek 官方通道按需搜索、引用来源与开关', async () => {
    const toggle = page.locator('[data-testid="web-search-toggle"]');
    await toggle.waitFor({ timeout: 5000 });
    assert.equal(await toggle.getAttribute('aria-pressed'), 'true');

    // Model decides not to search on an ordinary message: no search panel.
    const beforeUsers = await page.locator('.msg-user-bubble').count();
    await page.locator('.composer-input').fill('好的，普通问候一下');
    await page.locator('.composer-input').press('Enter');
    await page.waitForFunction((n) => document.querySelectorAll('.msg-user-bubble').length > n, beforeUsers, { timeout: 10000 });
    await page.waitForFunction(() => !document.querySelector('.send-btn.stop-btn'), null, { timeout: 25000 });
    const lastNormal = page.locator('.msg-assistant').last();
    await lastNormal.locator('.markdown-body').waitFor({ timeout: 10000 });
    assert.equal(await lastNormal.locator('[data-testid="web-search-panel"]').count(), 0);

    // Let toasts from the previous step dismiss so the web-search screenshot is clean.
    await page.waitForFunction(() => document.querySelectorAll('.toast').length === 0, null, { timeout: 12000 }).catch(() => {});

    // Search request goes through the official server-side tool and renders citations + sources.
    const beforeSearch = await page.locator('.msg-user-bubble').count();
    await page.locator('.composer-input').fill('帮我联网搜索一下宁波今天的天气');
    await page.locator('.composer-input').press('Enter');
    await page.waitForFunction((n) => document.querySelectorAll('.msg-user-bubble').length > n, beforeSearch, { timeout: 10000 });
    await page.waitForSelector('[data-testid="web-search-panel"]', { timeout: 8000 });
    await page.waitForFunction(
      () => {
        const els = document.querySelectorAll('.msg-assistant .markdown-body');
        const el = els[els.length - 1];
        return (el?.textContent || '').includes('宁波今天晴');
      },
      null,
      { timeout: 20000 },
    );
    await page.waitForFunction(() => !document.querySelector('.send-btn.stop-btn'), null, { timeout: 25000 });
    const lastSearch = page.locator('.msg-assistant').last();
    const panel = lastSearch.locator('[data-testid="web-search-panel"]');
    await panel.waitFor({ timeout: 5000 });
    assert.match(await panel.innerText(), /已联网搜索/);
    assert.match(await panel.innerText(), /1 次搜索/);
    const citeLinks = lastSearch.locator('.markdown-body a.citation-link');
    assert.equal(await citeLinks.count(), 2);
    assert.equal(await citeLinks.nth(0).getAttribute('href'), 'https://weather.example/nb');
    assert.equal(await citeLinks.nth(1).getAttribute('href'), 'https://forecast.example/nb');
    const sources = lastSearch.locator('[data-testid="web-sources"]');
    await sources.waitFor({ timeout: 5000 });
    assert.match(await sources.innerText(), /参考来源/);
    assert.match(await sources.innerText(), /宁波天气预报/);
    assert.match(await sources.innerText(), /宁波一周天气与出行建议/);
    await sleep(250);
    await page.screenshot({ path: path.join(shotDir, 'installed-12-web-search.png') });
    console.log('  screenshot: installed-12-web-search.png');

    const stats = await (await fetch(`http://127.0.0.1:${mockPort}/stats`)).json();
    const searchReq = [...stats.requests]
      .reverse()
      .find((r) => r.stream && !r.memory_extract && r.last_user.includes('帮我联网搜索一下宁波今天的天气'));
    assert.ok(searchReq, 'installed web search request missing');
    assert.equal(searchReq.web_search_declared, true);
    assert.deepEqual(searchReq.server_tools, ['deepseek_web_search']);
    assert.equal(searchReq.has_tools, false);
    assert.ok(
      stats.requests.some((r) => r.memory_extract && !r.tools_declared && !r.web_search_declared),
      'installed memory extraction must not declare web search tools',
    );

    // Toggle off from composer: official tool is no longer declared and no panel appears.
    await toggle.click();
    await page.waitForFunction(
      () => document.querySelector('[data-testid="web-search-toggle"]')?.getAttribute('aria-pressed') === 'false',
      null,
      { timeout: 5000 },
    );
    const beforeOff = await page.locator('.msg-user-bubble').count();
    await page.locator('.composer-input').fill('帮我联网搜索一下宁波明天的天气');
    await page.locator('.composer-input').press('Enter');
    await page.waitForFunction((n) => document.querySelectorAll('.msg-user-bubble').length > n, beforeOff, { timeout: 10000 });
    await page.waitForFunction(() => !document.querySelector('.send-btn.stop-btn'), null, { timeout: 20000 });
    const lastOff = page.locator('.msg-assistant').last();
    await lastOff.locator('.markdown-body').waitFor({ timeout: 10000 });
    assert.equal(await lastOff.locator('[data-testid="web-search-panel"]').count(), 0);
    const statsOff = await (await fetch(`http://127.0.0.1:${mockPort}/stats`)).json();
    const offReq = [...statsOff.requests]
      .reverse()
      .find((r) => r.stream && !r.memory_extract && r.last_user.includes('宁波明天的天气'));
    assert.ok(offReq, 'installed toggle-off request missing');
    assert.equal(offReq.web_search_declared, false);
    assert.equal(offReq.tools_declared, false);

    await toggle.click();
    await page.waitForFunction(
      () => document.querySelector('[data-testid="web-search-toggle"]')?.getAttribute('aria-pressed') === 'true',
      null,
      { timeout: 5000 },
    );
    const info = await page.evaluate(() => window.voiceChat.getBackendInfo());
    let persisted = null;
    for (let i = 0; i < 30; i += 1) {
      const cfgResp = await (await fetch(`${info.baseUrl}/api/config`, { headers: { 'X-App-Token': info.token } })).json();
      persisted = cfgResp.config.web_search_enabled;
      if (persisted === true) break;
      await sleep(150);
    }
    assert.equal(persisted, true);
  });

  await step('安装版 2.6.0：余额查询、实时速度/缓存命中、系统语音轻量配置与 API 语音测试', async () => {
    await page.locator('.foot-btn').click();
    await page.waitForSelector('.settings-modal', { timeout: 5000 });
    await page.locator('.settings-tab', { hasText: '模型与 API' }).click();
    await page.waitForSelector('[data-testid="balance-card"]', { timeout: 8000 });
    await page.waitForFunction(
      () => (document.querySelector('[data-testid="balance-amount"]')?.textContent || '').includes('88.60'),
      null,
      { timeout: 8000 },
    );
    const balanceText = await page.locator('[data-testid="balance-card"]').innerText();
    console.log('  installed balance card:', JSON.stringify(balanceText));
    assert.match(balanceText, /可用余额/);
    assert.match(balanceText, /¥88\.60/);
    assert.match(balanceText, /赠送余额 ¥8\.60/);
    assert.match(balanceText, /充值余额 ¥80\.00/);
    await page.locator('[data-testid="balance-section"]').scrollIntoViewIfNeeded();
    await sleep(200);
    await page.screenshot({ path: path.join(shotDir, 'installed-13-balance.png') });
    console.log('  screenshot: installed-13-balance.png');

    await page.locator('.settings-tab', { hasText: '语音' }).click();
    await page.waitForSelector('[data-testid="speech-engine-section"]', { timeout: 5000 });
    // API TTS / STT draft tests against the mock provider.
    await page.locator('[data-testid="tts-engine-api"]').click();
    await page.waitForSelector('[data-testid="tts-api-config"]', { timeout: 4000 });
    await page.locator('[data-testid="tts-api-config"]').scrollIntoViewIfNeeded();
    await page.locator('[data-testid="test-tts-api-btn"]').click();
    await page.waitForSelector('[data-testid="tts-api-test-result"]', { timeout: 10000 });
    assert.equal(await page.locator('[data-testid="tts-api-test-result"].test-ok').count(), 1);
    await page.locator('[data-testid="stt-engine-api"]').click();
    await page.waitForSelector('[data-testid="stt-api-config"]', { timeout: 4000 });
    await page.locator('[data-testid="stt-api-config"]').scrollIntoViewIfNeeded();
    await page.locator('[data-testid="test-stt-api-btn"]').click();
    await page.waitForSelector('[data-testid="stt-api-test-result"]', { timeout: 10000 });
    assert.equal(await page.locator('[data-testid="stt-api-test-result"].test-ok').count(), 1);

    // One-click lightweight preset: Windows SAPI TTS + local SenseVoice.
    await page.locator('[data-testid="speech-engine-section"]').scrollIntoViewIfNeeded();
    await page.locator('[data-testid="lightweight-preset-btn"]').click();
    await page.waitForSelector('[data-testid="system-tts-config"]', { timeout: 4000 });
    assert.equal(await page.locator('[data-testid="tts-engine-system"]').getAttribute('aria-checked'), 'true');
    assert.equal(await page.locator('[data-testid="stt-engine-local"]').getAttribute('aria-checked'), 'true');
    await page.waitForFunction(
      () => document.querySelectorAll('[data-testid="tts-system-voice"] option').length > 1,
      null,
      { timeout: 10000 },
    );
    const sysOptions = await page.locator('[data-testid="tts-system-voice"] option').allInnerTexts();
    assert.ok(sysOptions.some((t) => /Huihui/i.test(t)), JSON.stringify(sysOptions));
    await page.locator('[data-testid="system-tts-config"]').scrollIntoViewIfNeeded();
    await sleep(200);
    await page.screenshot({ path: path.join(shotDir, 'installed-14-system-tts.png') });
    console.log('  screenshot: installed-14-system-tts.png');

    await page.locator('.settings-foot .btn-primary').click();
    await page.waitForFunction(
      () => Array.from(document.querySelectorAll('.toast-text')).some((el) => (el.textContent || '').includes('设置已保存')),
      null,
      { timeout: 8000 },
    );
    await page.locator('.modal-close-inline').click();
    await page.waitForSelector('.settings-modal', { state: 'detached', timeout: 4000 });

    const info = await page.evaluate(() => window.voiceChat.getBackendInfo());
    let health = null;
    for (let i = 0; i < 30; i += 1) {
      health = await (await fetch(`${info.baseUrl}/health`)).json();
      if (health?.engine?.ready && health.engine.tts_mode === 'system' && health.engine.asr_mode === 'local') break;
      await sleep(250);
    }
    console.log('  installed lightweight health:', JSON.stringify(health?.engine));
    assert.equal(health.engine.ready, true);
    assert.equal(health.engine.tts_mode, 'system');
    assert.equal(health.engine.asr_mode, 'local');
    assert.match(health.engine.tts_label, /Windows/);
    await page.waitForFunction(
      () => (document.querySelector('.engine-pill-text')?.textContent || '').includes('就绪'),
      null,
      { timeout: 10000 },
    );

    const before = await page.locator('.msg-user-bubble').count();
    await page.locator('.composer-input').fill('再简短打个招呼');
    await page.locator('.composer-input').press('Enter');
    await page.waitForFunction((n) => document.querySelectorAll('.msg-user-bubble').length > n, before, { timeout: 10000 });
    await page.waitForFunction(() => !document.querySelector('.send-btn.stop-btn'), null, { timeout: 20000 });
    const last = page.locator('.msg-assistant').last();
    await last.locator('[data-testid="msg-stats"]').waitFor({ timeout: 8000 });
    const statsText = await last.locator('[data-testid="msg-stats"]').innerText();
    console.log('  installed msg stats:', JSON.stringify(statsText));
    assert.match(statsText, /输出速度/);
    assert.match(statsText, /tok\/s/);
    assert.match(statsText, /60 tokens/);
    assert.match(statsText, /缓存命中/);
    assert.match(statsText, /32\/42/);
    assert.equal(await last.locator('[data-testid="web-search-panel"]').count(), 0);
    await last.locator('button[title="朗读这条回复"]').click();
    await page.waitForSelector('.msg-assistant .msg-action-btn.active', { timeout: 10000 });
    assert.match(await last.locator('.msg-action-btn.active').innerText(), /合成中|停止朗读/);
    await page.waitForFunction(() => document.querySelectorAll('.msg-action-btn.active').length === 0, null, { timeout: 30000 });
    await sleep(250);
    await page.screenshot({ path: path.join(shotDir, 'installed-15-msg-stats.png') });
    console.log('  screenshot: installed-15-msg-stats.png');
    assert.equal(await page.locator('.toast-error').count(), 0);

    const stats = await (await fetch(`http://127.0.0.1:${mockPort}/stats`)).json();
    assert.ok(stats.tts_requests.length >= 1 && stats.stt_requests.length >= 1, 'API speech test requests missing');
    assert.ok(stats.tts_requests.some((r) => r.path.includes('/audio/speech')), 'API TTS path missing');
    assert.ok(stats.stt_requests.some((r) => r.path.includes('/audio/transcriptions')), 'API STT path missing');
  });

  await step('安装版 2.8.0：外部 Agent 接入（DeepSeek Harness/Codex 预设、自定义命令对话）与内嵌 PowerShell/CMD 终端', async () => {
    const agentTmp = fs.mkdtempSync(path.join(os.tmpdir(), 'vc-installed-agent-'));
    const mockAgent = path.join(agentTmp, 'mock_agent.mjs');
    fs.copyFileSync(path.join(root, 'tests', 'mock_agent.mjs'), mockAgent);
    const customCmd = `node "${mockAgent}" {prompt}`;
    await page.locator('.foot-btn').click();
    await page.waitForSelector('.settings-modal', { timeout: 5000 });
    await page.waitForSelector('[data-testid="settings-tab-agent"]', { timeout: 4000 });
    await page.locator('[data-testid="settings-tab-agent"]').click();
    await page.waitForSelector('[data-testid="agent-settings-section"]', { timeout: 5000 });
    await page.waitForSelector('[data-testid="agent-card-dsh"]', { timeout: 20000 });
    await page.waitForSelector('[data-testid="agent-card-codex"]', { timeout: 5000 });
    const agentSectionText = await page.locator('[data-testid="agent-settings-section"]').innerText();
    assert.match(agentSectionText, /DeepSeek Harness/);
    assert.match(agentSectionText, /Codex CLI/);
    assert.equal(await page.locator('[data-testid="terminal-settings-section"]').count(), 1);

    await page.locator('[data-testid="agent-card-custom"]').scrollIntoViewIfNeeded();
    await page.locator('[data-testid="agent-card-custom"]').click();
    await page.waitForSelector('[data-testid="agent-custom-command"]', { timeout: 4000 });
    await page.locator('[data-testid="agent-custom-command"]').fill(customCmd);
    await page.locator('[data-testid="agent-workspace-input"]').fill(agentTmp);
    await page.locator('[data-testid="agent-test-btn"]').click();
    await page.waitForSelector('[data-testid="agent-test-result"].test-result-ok', { timeout: 15000 });
    await page.locator('[data-testid="terminal-settings-section"]').scrollIntoViewIfNeeded();
    await sleep(200);
    await page.screenshot({ path: path.join(shotDir, 'installed-16-agent-settings.png') });
    console.log('  screenshot: installed-16-agent-settings.png');

    await page.locator('.settings-foot .btn-primary').click();
    await page.waitForFunction(
      () => Array.from(document.querySelectorAll('.toast-text')).some((el) => (el.textContent || '').includes('设置已保存')),
      null,
      { timeout: 8000 },
    );
    await page.locator('.modal-close-inline').click();
    await page.waitForSelector('.settings-modal', { state: 'detached', timeout: 4000 });

    await page.waitForSelector('[data-testid="active-agent-pill"]', { timeout: 5000 });
    assert.match(await page.locator('[data-testid="active-agent-pill"]').innerText(), /自定义 Agent/);
    await page.waitForSelector('.agent-banner', { timeout: 4000 });
    assert.match(await page.locator('.composer-input').getAttribute('placeholder'), /自定义 Agent/);

    const beforeAgent = await page.locator('.msg-user-bubble').count();
    await page.locator('.composer-input').fill('帮我检查当前目录');
    await page.locator('.composer-input').press('Enter');
    await page.waitForFunction((n) => document.querySelectorAll('.msg-user-bubble').length > n, beforeAgent, { timeout: 10000 });
    await page.waitForFunction(
      () => {
        const els = document.querySelectorAll('.msg-assistant .markdown-body');
        const el = els[els.length - 1];
        return (el?.textContent || '').includes('任务完成');
      },
      null,
      { timeout: 20000 },
    );
    await page.waitForFunction(() => !document.querySelector('.send-btn.stop-btn'), null, { timeout: 20000 });
    const agentReply = await page.locator('.msg-assistant').last().innerText();
    console.log('  installed external agent reply:', JSON.stringify(agentReply.slice(0, 280)));
    assert.match(agentReply, /\[外部 Agent\] 收到任务：帮我检查当前目录/);
    const statsAgent = await (await fetch(`http://127.0.0.1:${mockPort}/stats`)).json();
    assert.equal(
      statsAgent.requests.some((r) => String(r.last_user || '').includes('帮我检查当前目录')),
      false,
      'external agent chat must bypass the built-in LLM API in installed build',
    );
    await sleep(150);
    await page.screenshot({ path: path.join(shotDir, 'installed-17-agent-chat.png') });
    console.log('  screenshot: installed-17-agent-chat.png');

    await page.locator('[data-testid="terminal-toggle"]').click();
    await page.waitForSelector('.terminal-panel[data-open="true"]', { timeout: 4000 });
    await page.waitForSelector('[data-testid="terminal-input"]', { timeout: 4000 });
    await page.waitForFunction(
      () => document.querySelector('.terminal-shell-pill')?.textContent === 'PowerShell',
      null,
      { timeout: 6000 },
    );
    await page.locator('[data-testid="terminal-input"]').fill('echo 安装版终端中文');
    await page.locator('[data-testid="terminal-input"]').press('Enter');
    await page.waitForFunction(
      () => document.querySelectorAll('.terminal-entry[data-status="success"]').length >= 1,
      null,
      { timeout: 15000 },
    );
    let termText = await page.locator('.terminal-entry').last().innerText();
    console.log('  installed terminal PS echo:', JSON.stringify(termText));
    assert.match(termText, /安装版终端中文/);

    await page.locator('[data-testid="terminal-switch-cmd"]').click();
    await page.waitForFunction(
      () => document.querySelector('.terminal-shell-pill')?.textContent === 'CMD',
      null,
      { timeout: 10000 },
    );
    await sleep(500);
    await page.locator('[data-testid="terminal-input"]').fill('echo CMD安装版');
    await page.locator('[data-testid="terminal-input"]').press('Enter');
    await page.waitForFunction(
      () => document.querySelectorAll('.terminal-entry[data-status="success"]').length >= 2,
      null,
      { timeout: 15000 },
    );
    termText = await page.locator('.terminal-entry').last().innerText();
    console.log('  installed terminal CMD echo:', JSON.stringify(termText));
    assert.match(termText, /CMD安装版/);
    await sleep(200);
    await page.screenshot({ path: path.join(shotDir, 'installed-18-terminal.png') });
    console.log('  screenshot: installed-18-terminal.png');

    await page.locator('[data-testid="terminal-close"]').click();
    await page.waitForFunction(
      () => document.querySelector('.terminal-panel')?.getAttribute('data-open') === 'false',
      null,
      { timeout: 3000 },
    );

    await page.locator('[data-testid="active-agent-pill"]').click();
    await page.waitForSelector('.settings-modal', { timeout: 5000 });
    await page.waitForSelector('[data-testid="agent-card-builtin"]', { timeout: 5000 });
    await page.locator('[data-testid="agent-card-builtin"]').click();
    await page.locator('.settings-foot .btn-primary').click();
    await page.waitForFunction(
      () => Array.from(document.querySelectorAll('.toast-text')).some((el) => (el.textContent || '').includes('设置已保存')),
      null,
      { timeout: 8000 },
    );
    await page.locator('.modal-close-inline').click();
    await page.waitForSelector('.settings-modal', { state: 'detached', timeout: 4000 });
    await page.waitForSelector('[data-testid="active-agent-pill"]', { state: 'detached', timeout: 4000 });
    assert.equal(await page.locator('.agent-banner').count(), 0);
  });

  await step('安装版运行日志与资源校验', async () => {
    const info = await page.evaluate(() => window.voiceChat.getBackendInfo());
    assert.ok(fs.existsSync(info.logPath), `missing log: ${info.logPath}`);
    const log = fs.readFileSync(info.logPath, 'utf8');
    assert.match(log, /Uvicorn running on http:\/\/127\.0\.0\.1:/);
    assert.match(log, /Breeze TTS 2 ready/);
    assert.ok(log.includes('Breeze TTS 2'), 'expected Breeze TTS 2 backend log');
    console.log('  backend log:', info.logPath);
    assert.equal(consoleErrors.length, 0, `console errors: ${consoleErrors.join(' | ')}`);
  });

  console.log(`INSTALLED APP TEST PASSED (${passed} steps)`);
  fs.writeFileSync(path.join(shotDir, 'installed-test.log'), `PASSED ${passed}\n`);
}

main()
  .catch((err) => {
    console.error(err);
    process.exitCode = 1;
  })
  .finally(async () => {
    try {
      await app?.close();
    } catch {}
    try {
      mock?.kill();
    } catch {}
    try {
      for (const pid of snapshotCalc()) {
        if (!calcBefore.has(pid)) {
          try {
            execFileSync('taskkill', ['/F', '/PID', String(pid)], { stdio: 'ignore', windowsHide: true });
          } catch {}
        }
      }
    } catch {}
    await sleep(500);
  });