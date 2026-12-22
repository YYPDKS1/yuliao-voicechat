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