import { _electron as electron } from 'playwright-core';
import assert from 'node:assert/strict';
import { execFileSync, spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, '..');
const electronExe = path.join(root, 'node_modules', 'electron', 'dist', 'electron.exe');
const python = path.join(root, '.venv', 'Scripts', 'python.exe');
const mockPort = 17999;
const shotDir = path.join(root, 'screenshots');
fs.mkdirSync(shotDir, { recursive: true });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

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

function killPid(pid) {
  try {
    execFileSync('taskkill', ['/F', '/PID', String(pid)], { stdio: 'ignore', windowsHide: true });
  } catch {}
}

let mock;
let passed = 0;
const failures = [];

async function waitHttp(url, timeoutMs = 15000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const res = await fetch(url);
      if (res.ok) return true;
    } catch {}
    await sleep(150);
  }
  return false;
}

function seedConfig(dataDir, overrides = {}) {
  fs.mkdirSync(dataDir, { recursive: true });
  fs.writeFileSync(
    path.join(dataDir, 'config.json'),
    JSON.stringify(
      {
        api_key: 'sk-e2e-test-key-9876',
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
        ...overrides,
      },
      null,
      2,
    ),
  );
}

function makePaddedMicWav(src, dst, padSeconds = 2.2) {
  const buf = fs.readFileSync(src);
  if (buf.toString('ascii', 0, 4) !== 'RIFF' || buf.toString('ascii', 8, 12) !== 'WAVE') {
    throw new Error('unexpected WAV header');
  }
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

async function launchApp(label, { config = null, fakeAudio = true } = {}) {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), `vc-e2e-${label}-`));
  const dataDir = path.join(tmp, 'data');
  const userDataDir = path.join(tmp, 'userData');
  fs.mkdirSync(dataDir, { recursive: true });
  fs.mkdirSync(userDataDir, { recursive: true });
  if (config) seedConfig(dataDir, config);

  let fakeMic = '';
  if (fakeAudio) {
    fakeMic = path.join(tmp, 'fake-mic.wav');
    makePaddedMicWav(
      path.join(root, 'backend', 'models', 'sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17', 'test_wavs', 'zh.wav'),
      fakeMic,
      2.2,
    );
  }

  const env = {
    ...process.env,
    VOICECHAT_USER_DATA_DIR: userDataDir,
    VOICECHAT_DATA_DIR: dataDir,
    VOICECHAT_ALLOW_MULTI: '1',
  };
  if (fakeMic) env.VOICECHAT_FAKE_AUDIO = fakeMic;

  const app = await electron.launch({
    executablePath: electronExe,
    args: ['.'],
    cwd: root,
    env,
    timeout: 60000,
  });
  const page = await app.firstWindow({ timeout: 30000 });
  const pageErrors = [];
  page.on('pageerror', (err) => {
    pageErrors.push(err.message);
    console.log(`  [pageerror:${label}]`, err.message);
  });
  page.on('console', (msg) => {
    if (msg.type() === 'error') {
      console.log(`  [console.error:${label}]`, msg.text());
      pageErrors.push(msg.text());
    }
  });
  return { app, page, tmp, dataDir, userDataDir, label, pageErrors };
}

async function shot(page, name) {
  const file = path.join(shotDir, name);
  await page.screenshot({ path: file });
  console.log('  screenshot:', name);
}

async function step(name, fn) {
  const started = Date.now();
  try {
    await fn();
    passed += 1;
    console.log(`PASS  ${name} (${((Date.now() - started) / 1000).toFixed(1)}s)`);
  } catch (err) {
    failures.push({ name, error: err });
    console.log(`FAIL  ${name}: ${err?.stack || err}`);
    throw err;
  }
}

async function sendText(page, text) {
  const before = await page.locator('.msg-user-bubble').count();
  await page.locator('.composer-input').fill(text);
  await page.locator('.composer-input').press('Enter');
  await page.waitForFunction((n) => document.querySelectorAll('.msg-user-bubble').length > n, before, { timeout: 5000 });
  const bubbles = page.locator('.msg-user-bubble');
  assert.equal((await bubbles.last().innerText()).trim(), text);
}

async function waitStreamDone(page, timeout = 25000) {
  await page.waitForFunction(() => !document.querySelector('.send-btn.stop-btn'), null, { timeout });
}

async function waitEngineReady(page, timeout = 120000) {
  await page.waitForFunction(
    () => (document.querySelector('.engine-pill-text')?.textContent || '').includes('就绪'),
    null,
    { timeout },
  );
}

async function waitSilent(page, timeout = 60000) {
  await page.waitForFunction(() => !document.querySelector('.msg-action-btn.active'), null, { timeout });
}

async function main() {
  mock = spawn(python, ['-u', path.join(root, 'tools', 'mock_deepseek.py'), '--port', String(mockPort)], {
    cwd: root,
    windowsHide: true,
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  mock.stderr.on('data', (d) => process.stderr.write(`[mock] ${d}`));
  if (!(await waitHttp(`http://127.0.0.1:${mockPort}/health`))) throw new Error('mock server failed to start');

  // ========================================================================
  // Run 1: full chat / voice / settings journey
  // ========================================================================
  const run1 = await launchApp('main', { config: {} });
  const { app, page } = run1;

  try {
    await step('启动并进入主界面（本地引擎加载完成）', async () => {
      await page.waitForSelector('.empty-state', { timeout: 60000 });
      assert.equal(await page.title(), '语聊');
      await waitEngineReady(page);
      assert.equal(await page.locator('.notice-key').count(), 0);
      assert.equal(await page.locator('.history-item').count(), 0);
      const shortcutOk = await app.evaluate(({ globalShortcut }) => globalShortcut.isRegistered('Control+Alt+Escape'));
      assert.equal(shortcutOk, true, 'global emergency shortcut Ctrl+Alt+Esc should be registered');
      await shot(page, '01-empty-light.png');
    });

    await step('文本对话：流式回复 + 自动朗读', async () => {
      await sendText(page, '简短地打个招呼');
      const last = page.locator('.msg-assistant').last();
      await last.locator('.markdown-body').waitFor({ timeout: 10000 });
      await page.waitForFunction(
        () => {
          const els = document.querySelectorAll('.msg-assistant .markdown-body');
          const el = els[els.length - 1];
          return (el?.textContent || '').includes('好的，这是简短回复。');
        },
        null,
        { timeout: 10000 },
      );
      await waitStreamDone(page);
      assert.equal(await page.locator('.history-item').count(), 1);
      // Auto-speak should kick in after chat_done.
      const activeBtn = page.locator('.msg-assistant').last().locator('.msg-action-btn.active');
      await activeBtn.waitFor({ state: 'visible', timeout: 15000 });
      await shot(page, '02-chat-autospeak.png');
      const activeText = await activeBtn.innerText();
      assert.match(activeText, /合成中|停止朗读/);
      await waitSilent(page, 25000);
      const lastText = await page.locator('.msg-assistant').last().locator('.markdown-body').innerText();
      assert.match(lastText, /好的，这是简短回复。/);
    });

    await step('关闭自动朗读开关（持久化到后端配置）', async () => {
      const toggle = page.locator('.tool-toggle');
      assert.equal(await toggle.getAttribute('aria-pressed'), 'true');
      await toggle.click();
      await page.waitForFunction(
        () => document.querySelector('.tool-toggle')?.getAttribute('aria-pressed') === 'false',
        null,
        { timeout: 5000 },
      );
      await sleep(300);
    });

    await step('切到思考模型并验证思考过程面板', async () => {
      await page.locator('.model-trigger').click();
      await page.locator('.model-dropdown .model-option-label', { hasText: /^DeepSeek V4\.1 Flash · 思考$/ }).click();
      await page.waitForFunction(
        () => document.querySelector('.model-trigger-label')?.textContent === 'DeepSeek V4.1 Flash · 思考',
        null,
        { timeout: 5000 },
      );
      await sendText(page, '请简短地思考后回答');
      const last = page.locator('.msg-assistant').last();
      await last.locator('.reasoning').waitFor({ timeout: 10000 });
      await page.waitForFunction(
        () => {
          const els = document.querySelectorAll('.msg-assistant .markdown-body');
          const el = els[els.length - 1];
          return (el?.textContent || '').includes('好的，这是简短回复。');
        },
        null,
        { timeout: 10000 },
      );
      await waitStreamDone(page);
      const reasoningText = await last.locator('.reasoning').innerText();
      assert.match(reasoningText, /思考过程/);
      // Expand reasoning panel to inspect generated reasoning.
      await last.locator('.reasoning-summary').click();
      const bodyText = await last.locator('.reasoning-body').innerText();
      assert.match(bodyText, /语音链路|口语化/);
      const meta = await last.locator('.msg-meta').innerText();
      assert.match(meta, /思考/);
      await shot(page, '03-thinking.png');
      // Auto-speak is off: no active speaking action should appear.
      await sleep(600);
      assert.equal(await page.locator('.msg-action-btn.active').count(), 0);
    });

    await step('手动朗读：开始合成播放并中途停止', async () => {
      const shortReply = page.locator('.msg-assistant').filter({ hasText: '好的，这是简短回复。' }).first();
      await shortReply.locator('.msg-action-btn').filter({ hasText: /^朗读$/ }).click();
      const active = shortReply.locator('.msg-action-btn.active');
      await active.waitFor({ timeout: 15000 });
      await shot(page, '03b-manual-tts.png');
      await active.click();
      await page.waitForFunction(() => !document.querySelector('.msg-action-btn.active'), null, { timeout: 5000 });
      assert.equal(await shortReply.locator('.msg-action-btn').filter({ hasText: /^朗读$/ }).count(), 1);
    });

    await step('切回快速模型', async () => {
      await page.locator('.model-trigger').click();
      await page.locator('.model-dropdown .model-option-label', { hasText: /^DeepSeek V4\.1 Flash$/ }).click();
      await page.waitForFunction(
        () => document.querySelector('.model-trigger-label')?.textContent === 'DeepSeek V4.1 Flash',
        null,
        { timeout: 5000 },
      );
    });

    await step('语音输入：录音 → 本地识别 → 自动发送 → 回复', async () => {
      const beforeUsers = await page.locator('.msg-user-bubble').count();
      // Simulate a transient "device busy" failure on the first two constraint attempts;
      // the recorder should fall back to simpler constraints and still start.
      await page.evaluate(() => {
        const md = navigator.mediaDevices;
        const orig = md.getUserMedia.bind(md);
        let remaining = 2;
        window.__micFallbackAttempts = 0;
        md.getUserMedia = async (constraints) => {
          window.__micFallbackAttempts += 1;
          if (remaining > 0) {
            remaining -= 1;
            throw new DOMException('simulated device busy', 'NotReadableError');
          }
          return orig(constraints);
        };
      });
      await page.locator('.mic-btn').click();
      await page.waitForSelector('.recorder-panel.recorder-recording', { timeout: 8000 });
      const micAttempts = await page.evaluate(() => window.__micFallbackAttempts);
      assert.equal(micAttempts, 3, 'recorder should retry getUserMedia with fallback constraints');
      console.log('  mic fallback attempts:', micAttempts);
      await sleep(1200);
      await shot(page, '04a-recording.png');
      // Wait for VAD auto-stop (or press finish as a fallback).
      let autoStopped = true;
      try {
        await page.waitForSelector('.recorder-panel', { state: 'detached', timeout: 16000 });
      } catch {
        autoStopped = false;
      }
      if (!autoStopped) {
        console.log('  VAD auto-stop timed out, clicking finish button');
        await page.locator('.rec-btn-finish').click();
        await page.waitForSelector('.recorder-panel', { state: 'detached', timeout: 15000 });
      } else {
        console.log('  VAD auto-stopped recording');
      }
      await page.waitForFunction((n) => document.querySelectorAll('.msg-user-bubble').length > n, beforeUsers, {
        timeout: 15000,
      });
      const recognized = (await page.locator('.msg-user-bubble').last().innerText()).trim();
      console.log('  ASR recognized:', JSON.stringify(recognized));
      assert.match(recognized, /开放|早上|下午|9点|九点/);
      const last = page.locator('.msg-assistant').last();
      await page.waitForFunction(
        () => {
          const els = document.querySelectorAll('.msg-assistant .markdown-body');
          const el = els[els.length - 1];
          return (el?.textContent || '').includes('完整的语音链路测试');
        },
        null,
        { timeout: 15000 },
      );
      await waitStreamDone(page);
      assert.equal((await last.locator('.msg-tag').innerText()).trim(), '语音提问');
      await shot(page, '04-voice-chat.png');
    });

    await step('停止生成与重新生成', async () => {
      const beforeAssistants = await page.locator('.msg-assistant').count();
      await sendText(page, '慢速测试一下停止功能');
      await page.waitForSelector('.send-btn.stop-btn', { timeout: 5000 });
      await page.waitForFunction(
        (n) => {
          const items = document.querySelectorAll('.msg-assistant');
          if (items.length <= n) return false;
          const last = items[items.length - 1];
          return (last.querySelector('.markdown-body')?.textContent || '').trim().length >= 5;
        },
        beforeAssistants,
        { timeout: 10000 },
      );
      await shot(page, '05a-streaming.png');
      await page.locator('.send-btn.stop-btn').click();
      await waitStreamDone(page);
      let last = page.locator('.msg-assistant').last();
      await last.locator('.msg-stopped').waitFor({ timeout: 4000 });
      assert.match(await last.locator('.msg-stopped').innerText(), /已停止生成/);
      await shot(page, '05-stopped.png');
      await last.locator('.msg-action-btn').filter({ hasText: '重新生成' }).click();
      await page.waitForSelector('.send-btn.stop-btn', { timeout: 5000 });
      await page.waitForFunction(
        () => {
          const els = document.querySelectorAll('.msg-assistant .markdown-body');
          const el = els[els.length - 1];
          return (el?.textContent || '').includes('完整的语音链路测试');
        },
        null,
        { timeout: 20000 },
      );
      await waitStreamDone(page);
      last = page.locator('.msg-assistant').last();
      assert.equal(await last.locator('.msg-stopped').count(), 0);
      const text = await last.locator('.markdown-body').innerText();
      assert.match(text, /还有什么想聊的吗/);
    });

    await step('错误提示卡片与重试入口', async () => {
      await sendText(page, '报错');
      const last = page.locator('.msg-assistant').last();
      await last.locator('.msg-error').waitFor({ timeout: 10000 });
      const errorText = await last.locator('.msg-error-head').innerText();
      console.log('  error card text:', JSON.stringify(errorText));
      assert.match(errorText, /模拟|服务|错误/);
      assert.equal(await last.locator('.msg-error-actions button', { hasText: '重试' }).count(), 1);
      await waitStreamDone(page);
      await shot(page, '06-error.png');
      await sendText(page, '简短恢复对话');
      await page.waitForFunction(
        () => {
          const els = document.querySelectorAll('.msg-assistant .markdown-body');
          const el = els[els.length - 1];
          return (el?.textContent || '').includes('好的，这是简短回复。');
        },
        null,
        { timeout: 10000 },
      );
      await waitStreamDone(page);
    });

    await step('沉浸式语音通话：连续聆听、自动朗读、续听、暂停/继续、打断与挂断', async () => {
      assert.equal(await page.evaluate(() => typeof window.voiceChat?.openSoundSettings), 'function');
      // Auto-speak toggle is off at this point — call mode must speak regardless.
      assert.equal(await page.locator('.tool-toggle').getAttribute('aria-pressed'), 'false');
      const beforeUsers = await page.locator('.msg-user-bubble').count();
      const beforeAssistants = await page.locator('.msg-assistant').count();
      const beforeHistory = await page.locator('.history-item').count();

      await page.locator('.call-btn').click();
      await page.waitForSelector('.voice-call', { timeout: 5000 });
      await page.waitForSelector('.voice-call[data-phase="listening"]', { timeout: 15000 });
      assert.match(await page.locator('.voice-call-status-text').innerText(), /正在聆听/);
      assert.equal(await page.locator('.voice-call-orb').count(), 1);
      await sleep(500);
      await shot(page, '18-voice-call-listening.png');

      await page.waitForFunction(
        (n) => document.querySelectorAll('.msg-user-bubble').length > n,
        beforeUsers,
        { timeout: 30000 },
      );
      await page.waitForSelector('.voice-call[data-phase="speaking"]', { timeout: 60000 });
      await page.waitForFunction(
        () => document.querySelector('.voice-call')?.getAttribute('data-speech-phase') === 'playing',
        null,
        { timeout: 45000 },
      );
      const callUserText = await page.locator('.voice-call-user').innerText();
      const callAssistantText = await page.locator('.voice-call-assistant').innerText();
      console.log('  call user caption:', JSON.stringify(callUserText));
      assert.match(callUserText, /开放|早上|下午|9点|九点/);
      assert.match(callAssistantText, /完整的语音链路测试/);
      assert.match(await page.locator('.voice-call-status-text').innerText(), /正在说话/);
      assert.equal(await page.locator('.tool-toggle').getAttribute('aria-pressed'), 'false');
      await sleep(700);
      await shot(page, '18b-voice-call-speaking.png');

      // Captions can be toggled off / on.
      await page.locator('.vc-captions-toggle').click();
      await page.waitForSelector('.voice-call-captions', { state: 'detached', timeout: 3000 });
      await page.locator('.vc-captions-toggle').click();
      await page.waitForSelector('.voice-call-captions', { timeout: 3000 });

      // When the spoken reply finishes naturally, the call automatically listens again.
      await page.waitForSelector('.voice-call[data-phase="listening"]', { timeout: 150000 });
      assert.equal(await page.locator('.msg-action-btn.active').count(), 0);
      assert.equal(await page.locator('.msg-user-bubble').count(), beforeUsers + 1);
      assert.equal(await page.locator('.msg-assistant').count(), beforeAssistants + 1);

      // Pause → resume via the orb.
      await page.locator('.voice-call-primary-action').click();
      await page.waitForSelector('.voice-call[data-phase="paused"]', { timeout: 5000 });
      assert.match(await page.locator('.voice-call-status-text').innerText(), /已暂停/);
      await sleep(250);
      await shot(page, '18c-voice-call-paused.png');
      await page.locator('.voice-call-orb').click();
      await page.waitForSelector('.voice-call[data-phase="listening"]', { timeout: 12000 });

      // Second turn: wait until it is thinking / speaking, then barge in.
      await page.waitForFunction(
        () => ['thinking', 'speaking'].includes(document.querySelector('.voice-call')?.getAttribute('data-phase') || ''),
        null,
        { timeout: 30000 },
      );
      await page.locator('.voice-call-primary-action').click();
      await page.waitForFunction(
        () => ['connecting', 'listening'].includes(document.querySelector('.voice-call')?.getAttribute('data-phase') || ''),
        null,
        { timeout: 10000 },
      );
      assert.equal(await page.locator('.voice-call[data-phase="speaking"]').count(), 0);

      // Esc hangs up and returns to the conversation.
      await page.keyboard.press('Escape');
      await page.waitForSelector('.voice-call', { state: 'detached', timeout: 5000 });
      assert.equal(await page.locator('.msg-action-btn.active').count(), 0);
      assert.equal(await page.locator('.history-item').count(), beforeHistory);
    });

    await step('设置弹窗：API、测试连接、语音试听、保存', async () => {
      await page.locator('.foot-btn').click();
      await page.waitForSelector('.settings-modal', { timeout: 5000 });
      assert.equal(await page.locator('.preset-card').count(), 3);
      const keyStatus = await page.locator('.key-status').innerText();
      assert.match(keyStatus, /已保存/);
      await sleep(350);
      await shot(page, '07-settings-api.png');

      await page.getByRole('button', { name: /测试连接/ }).click();
      await page.waitForSelector('.test-result', { timeout: 12000 });
      const testResult = await page.locator('.test-result').innerText();
      console.log('  test connection:', JSON.stringify(testResult));
      assert.equal(await page.locator('.test-result.test-ok').count(), 1);
      assert.match(testResult, /成功|正常|可用|连接/);

      await page.locator('.settings-tab', { hasText: '语音' }).click();
      await page.waitForSelector('.voice-card');
      assert.equal(await page.locator('.voice-card').count(), 12);
      assert.equal(await page.locator('.voice-tag').count() >= 12, true);
      assert.equal(await page.locator('.style-chip').count(), 7);
      await page.locator('.voice-filter-chip', { hasText: '女声' }).click();
      assert.equal(await page.locator('.voice-card').count(), 6);
      await page.locator('.voice-filter-chip', { hasText: '男声' }).click();
      assert.equal(await page.locator('.voice-card').count(), 6);
      await page.locator('.voice-filter-chip', { hasText: '全部' }).click();
      assert.equal(await page.locator('.voice-card').count(), 12);
      assert.equal(await page.locator('#set-voice-instruction').count(), 1);
      await sleep(300);
      await shot(page, '08-settings-voice.png');
      // Pick the new "晚晚" voice and layer the "温柔" style on it.
      await page.locator('.voice-card').filter({ hasText: '晚晚' }).click();
      await page.locator('.style-chip', { hasText: '温柔' }).click();
      await page.locator('.style-block').scrollIntoViewIfNeeded();
      await sleep(250);
      await shot(page, '08a-settings-voice-style.png');
      const firstPreview = page.locator('.voice-card').first().locator('.voice-preview-btn');
      await firstPreview.click();
      await page.waitForFunction(
        () => {
          const btn = document.querySelector('.voice-card .voice-preview-btn');
          return btn && /停止/.test(btn.textContent || '');
        },
        null,
        { timeout: 25000 },
      );
      await firstPreview.click();
      await page.waitForFunction(
        () => {
          const btn = document.querySelector('.voice-card .voice-preview-btn');
          return btn && /试听/.test(btn.textContent || '');
        },
        null,
        { timeout: 5000 },
      );
      assert.equal(await page.locator('.toast-error').count(), 0);

      // Custom Breeze voice-design description: preview it, then clear before saving.
      const customField = page.locator('#set-voice-instruction');
      const customPreview = page.locator('.voice-custom-field .link-btn');
      await customField.fill('一位成熟知性的女性，声音低沉有磁性，语速从容，语气温柔而笃定。');
      assert.match(await customPreview.innerText(), /试听自定义音色/);
      await page.locator('.settings-body').evaluate((el) => {
        el.scrollTop = el.scrollHeight;
      });
      await sleep(300);
      await shot(page, '08b-settings-voice-custom.png');
      await customPreview.click();
      await page.waitForFunction(
        () => /停止试听/.test(document.querySelector('.voice-custom-field .link-btn')?.textContent || ''),
        null,
        { timeout: 25000 },
      );
      await page.waitForFunction(
        () => !document.querySelector('.voice-custom-field .link-btn .spin'),
        null,
        { timeout: 5000 },
      );
      await customPreview.click();
      await page.waitForFunction(
        () => /试听自定义音色/.test(document.querySelector('.voice-custom-field .link-btn')?.textContent || ''),
        null,
        { timeout: 5000 },
      );
      assert.equal(await page.locator('.toast-error').count(), 0);
      await customField.fill('');

      await page.locator('.settings-foot .btn-primary').click();
      await page.waitForFunction(
        () => Array.from(document.querySelectorAll('.toast-text')).some((el) => (el.textContent || '').includes('设置已保存')),
        null,
        { timeout: 5000 },
      );

      await page.locator('.settings-tab', { hasText: '通用' }).click();
      const about = await page.locator('.about-box').innerText();
      assert.match(about, /SenseVoice/);
      assert.match(about, /Breeze TTS 2/);
      await sleep(300);
      await shot(page, '09-settings-general.png');
      await page.locator('.modal-close-inline').click();
      await page.waitForSelector('.settings-modal', { state: 'detached', timeout: 4000 });
    });

    await step('多服务商：自定义 API、协议切换、自动获取模型列表、测试连接与免 Key 对话', async () => {
      await page.locator('.foot-btn').click();
      await page.waitForSelector('.settings-modal', { timeout: 5000 });
      // DeepSeek provider catalog is populated from the backend.
      const providerOptions = await page.locator('#set-provider option').allInnerTexts();
      assert.ok(providerOptions.length >= 20, `expected many providers, got ${providerOptions.length}`);
      assert.ok(providerOptions.some((t) => /Anthropic Claude/.test(t)));
      assert.ok(providerOptions.some((t) => /Ollama/.test(t)));

      await page.locator('#set-provider').selectOption('custom');
      assert.match(await page.locator('.protocol-badge').innerText(), /OpenAI 兼容/);
      assert.equal(await page.locator('.key-status.ok').count(), 1);
      assert.match(await page.locator('.key-status').innerText(), /可留空/);
      // Custom endpoints can switch between OpenAI-compatible and native Anthropic protocols.
      await page.locator('.settings-body .segment', { hasText: 'Anthropic 原生' }).click();
      assert.match(await page.locator('.protocol-badge').innerText(), /Anthropic 原生/);
      await page.locator('.settings-body .segment', { hasText: 'OpenAI 兼容' }).click();
      assert.match(await page.locator('.protocol-badge').innerText(), /OpenAI 兼容/);

      await page.locator('#set-baseurl').fill(`http://127.0.0.1:${mockPort}`);
      await page.locator('#set-model').fill('');
      await page.locator('.model-fetch-btn').click();
      await page.waitForSelector('.test-result.test-ok', { timeout: 10000 });
      const modelsText = await page.locator('.test-result.test-ok').first().innerText();
      console.log('  fetched models:', JSON.stringify(modelsText));
      assert.match(modelsText, /已自动获取 3 个模型/);
      await page.waitForSelector('.model-picker-select', { timeout: 3000 });
      const modelOptions = await page.locator('.model-picker-select option').allInnerTexts();
      assert.deepEqual(modelOptions.slice(1), ['deepseek-flash', 'deepseek-v4-pro', 'mock-chat-extra']);
      await page.locator('.model-picker-select').selectOption('mock-chat-extra');
      assert.equal(await page.locator('#set-model').inputValue(), 'mock-chat-extra');

      await page.getByRole('button', { name: /测试连接/ }).click();
      await page.waitForFunction(
        () => Array.from(document.querySelectorAll('.test-result.test-ok')).some((el) => (el.textContent || '').includes('连接成功')),
        null,
        { timeout: 10000 },
      );
      const customTestText = await page.locator('.test-result.test-ok').last().innerText();
      assert.match(customTestText, /连接成功 · mock-chat-extra/);
      await page.locator('#set-model').scrollIntoViewIfNeeded();
      await sleep(250);
      await shot(page, '07b-settings-provider-custom.png');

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
      await page.waitForFunction(
        () => document.querySelector('.model-trigger-label')?.textContent === 'mock-chat-extra',
        null,
        { timeout: 5000 },
      );
      await page.locator('.model-trigger').click();
      await page.waitForSelector('.model-dropdown', { timeout: 3000 });
      assert.match(await page.locator('.model-dropdown').innerText(), /自定义 API · 当前模型/);
      assert.match(await page.locator('.model-dropdown').innerText(), /模型与 API 设置/);
      await sleep(200);
      await shot(page, '07c-model-menu-custom.png');
      await page.locator('.model-trigger').click();

      // A keyless custom provider must not be blocked by the API-key dialog.
      const assistantsBefore = await page.locator('.msg-assistant').count();
      await sendText(page, '简短测试自定义接口');
      await page.waitForFunction(
        () => {
          const els = document.querySelectorAll('.msg-assistant .markdown-body');
          const el = els[els.length - 1];
          return (el?.textContent || '').includes('好的，这是简短回复。');
        },
        null,
        { timeout: 10000 },
      );
      await waitStreamDone(page);
      assert.equal(await page.locator('.msg-assistant').count(), assistantsBefore + 1);
      assert.equal(await page.locator('.key-dialog').count(), 0);

      // Restore DeepSeek with key and verify fetching models / test connection again.
      await page.locator('.foot-btn').click();
      await page.waitForSelector('.settings-modal', { timeout: 5000 });
      await page.locator('#set-provider').selectOption('deepseek');
      assert.match(await page.locator('.key-status.missing').innerText(), /尚未配置/);
      await page.locator('#set-baseurl').fill(`http://127.0.0.1:${mockPort}`);
      await page.locator('.settings-section:has(.key-status-row) input').first().fill('sk-e2e-test-key-9876');
      await page.locator('#set-model').fill('deepseek-flash');
      await page.locator('.model-fetch-btn').click();
      await page.waitForSelector('.test-result.test-ok', { timeout: 10000 });
      assert.match(await page.locator('.test-result.test-ok').first().innerText(), /已自动获取 3 个模型/);
      await page.locator('.model-picker-select').selectOption('deepseek-flash');
      await page.getByRole('button', { name: /测试连接/ }).click();
      await page.waitForFunction(
        () => Array.from(document.querySelectorAll('.test-result.test-ok')).some((el) => (el.textContent || '').includes('连接成功')),
        null,
        { timeout: 10000 },
      );
      assert.match(await page.locator('.test-result.test-ok').last().innerText(), /连接成功 · deepseek-flash/);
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
      await page.waitForFunction(
        () => document.querySelector('.model-trigger-label')?.textContent === 'DeepSeek V4.1 Flash',
        null,
        { timeout: 5000 },
      );
    });

    await step('本地参考音频克隆：上传 WAV → 自动识别参考文本 → 保存、试听、选用并持久化', async () => {
      await page.locator('.foot-btn').click();
      await page.waitForSelector('.settings-modal', { timeout: 5000 });
      await page.locator('.settings-tab', { hasText: '语音' }).click();
      await page.waitForSelector('.custom-voice-section', { timeout: 5000 });
      assert.equal(await page.locator('.custom-voice-card').count(), 0);
      assert.match(await page.locator('.custom-voice-intro').innerText(), /离线克隆/);
      await page.locator('.custom-voice-section').scrollIntoViewIfNeeded();
      await sleep(250);
      await shot(page, '24-custom-voice-empty.png');

      await page.locator('#custom-voice-file').setInputFiles(path.join(root, 'tests', 'fixtures', 'reference-zh.wav'));
      await page.waitForFunction(
        () => (document.querySelector('[data-testid="custom-voice-file-meta"]')?.textContent || '').includes('reference-zh.wav'),
        null,
        { timeout: 10000 },
      );
      const fileMeta = await page.locator('[data-testid="custom-voice-file-meta"]').innerText();
      console.log('  custom voice file meta:', JSON.stringify(fileMeta));
      assert.match(fileMeta, /5\.[0-9] 秒/);
      assert.match(fileMeta, /24 kHz 单声道 WAV/);
      // Name is auto-filled from the file name; replace it with a friendly Chinese name.
      await page.locator('#custom-voice-name').fill('E2E 专属音色');
      assert.equal(await page.locator('#custom-voice-ref-text').inputValue(), '');
      await page.locator('.custom-voice-create-btn').click();
      await page.waitForSelector('.custom-voice-card', { timeout: 45000 });
      await page.waitForFunction(
        () => (document.querySelector('.custom-voice-card')?.textContent || '').includes('E2E 专属音色'),
        null,
        { timeout: 10000 },
      );
      const card = page.locator('.custom-voice-card').first();
      const cardText = await card.innerText();
      console.log('  custom voice card:', JSON.stringify(cardText));
      assert.match(cardText, /参考克隆/);
      assert.match(cardText, /参考文本：.+/);
      assert.match(cardText, /本地参考克隆 · 5\.[0-9] 秒/);
      assert.equal(await card.getAttribute('aria-checked'), 'true');
      assert.equal(await page.locator('#custom-voice-name').inputValue(), '');
      assert.equal(await page.locator('.custom-voice-error').count(), 0);
      await page.locator('.custom-voice-section').scrollIntoViewIfNeeded();
      await sleep(300);
      await shot(page, '24a-custom-voice-created.png');

      // Preview the cloned timbre (REST TTS → saved Breeze anchor → streamed WAV).
      const previewBtn = card.locator('.voice-preview-btn');
      await previewBtn.click();
      await page.waitForFunction(
        () => /停止/.test(document.querySelector('.custom-voice-card .voice-preview-btn')?.textContent || ''),
        null,
        { timeout: 45000 },
      );
      assert.equal(await page.locator('.toast-error').count(), 0);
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

      // Persisted config, local metadata + reference clip, and Breeze anchor.
      const info = await page.evaluate(() => window.voiceChat.getBackendInfo());
      const cfgResp = await (await fetch(`${info.baseUrl}/api/config`, { headers: { 'X-App-Token': info.token } })).json();
      const saved = cfgResp.custom_voices?.[0];
      assert.ok(saved && /^custom_[0-9a-f]{10}$/.test(saved.id), `unexpected custom voice: ${JSON.stringify(saved)}`);
      assert.equal(saved.name, 'E2E 专属音色');
      assert.match(saved.ref_text, /开放时间|早上|下午/);
      assert.equal(cfgResp.config.voice_id, saved.id);
      const voicesDir = path.join(run1.dataDir, 'voices');
      assert.ok(fs.existsSync(path.join(voicesDir, 'voices.json')));
      assert.ok(fs.existsSync(path.join(voicesDir, 'audio', `${saved.id}.wav`)));
      const anchorPath = path.join(process.env.LOCALAPPDATA || '', 'VoiceChat', 'engine', 'breeze-voices', `${saved.id}.breeze`);
      assert.ok(fs.existsSync(anchorPath), `missing Breeze anchor: ${anchorPath}`);
      // Preview WAV payload is a real cloned speech clip.
      const ttsRes = await fetch(`${info.baseUrl}/api/tts`, {
        method: 'POST',
        headers: { 'X-App-Token': info.token, 'Content-Type': 'application/json' },
        body: JSON.stringify({ text: '你好，这是专属音色测试。', voice_id: saved.id }),
      });
      assert.equal(ttsRes.status, 200);
      const wav = Buffer.from(await ttsRes.arrayBuffer());
      assert.equal(wav.toString('ascii', 0, 4), 'RIFF');
      assert.ok(wav.length > 10000, `preview wav too small: ${wav.length}`);

      // Normal chat reply spoken through the selected custom voice (WS synthesize path).
      await sendText(page, '简短地打个招呼');
      await page.waitForFunction(
        () => Array.from(document.querySelectorAll('.msg-assistant .markdown-body')).some((el) => (el.textContent || '').includes('好的，这是简短回复。')),
        null,
        { timeout: 15000 },
      );
      await waitStreamDone(page);
      const lastAssistant = page.locator('.msg-assistant').last();
      await lastAssistant.locator('button[title="朗读这条回复"]').click();
      await page.waitForFunction(
        () => !!document.querySelector('.msg-assistant .msg-action-btn.active'),
        null,
        { timeout: 30000 },
      );
      const activeSpeak = lastAssistant.locator('.msg-action-btn.active');
      assert.match(await activeSpeak.innerText(), /合成中|停止朗读/);
      await sleep(300);
      await shot(page, '24c-custom-voice-speaking.png');
      await waitSilent(page, 60000);
      assert.equal(await page.locator('.toast-error').count(), 0);
    });

    await step('自定义音色删除与回退：删除当前音色 → 恢复默认音色并清理本地文件', async () => {
      await page.locator('.foot-btn').click();
      await page.waitForSelector('.settings-modal', { timeout: 5000 });
      await page.locator('.settings-tab', { hasText: '语音' }).click();
      await page.waitForSelector('.custom-voice-card', { timeout: 5000 });
      const card = page.locator('.custom-voice-card').first();
      assert.equal(await card.getAttribute('aria-checked'), 'true');
      await page.locator('.custom-voice-delete-btn').click();
      assert.match(await card.innerText(), /删除后需重新上传参考音频/);
      await sleep(200);
      await shot(page, '24b-custom-voice-delete-confirm.png');
      await page.locator('.custom-voice-confirm-btn').click();
      await page.waitForFunction(
        () => document.querySelectorAll('.custom-voice-card').length === 0,
        null,
        { timeout: 10000 },
      );
      await page.waitForFunction(
        () => Array.from(document.querySelectorAll('.toast-text')).some((el) => (el.textContent || '').includes('已删除自定义音色')),
        null,
        { timeout: 5000 },
      );
      // Saved config fell back to the default preset, and the card is gone.
      const info = await page.evaluate(() => window.voiceChat.getBackendInfo());
      const cfgResp = await (await fetch(`${info.baseUrl}/api/config`, { headers: { 'X-App-Token': info.token } })).json();
      assert.equal(cfgResp.config.voice_id, 'zf_008');
      assert.equal((cfgResp.custom_voices || []).length, 0);
      const voicesDir = path.join(run1.dataDir, 'voices');
      const audioDir = path.join(voicesDir, 'audio');
      assert.equal(fs.existsSync(audioDir) ? fs.readdirSync(audioDir).filter((f) => f.endsWith('.wav')).length : 0, 0);
      // MP3 reference files are decoded + resampled locally in the renderer too.
      await page.locator('#custom-voice-file').setInputFiles(path.join(root, 'tests', 'fixtures', 'reference-zh.mp3'));
      await page.waitForFunction(
        () => (document.querySelector('[data-testid="custom-voice-file-meta"]')?.textContent || '').includes('reference-zh.mp3'),
        null,
        { timeout: 10000 },
      );
      const mp3Meta = await page.locator('[data-testid="custom-voice-file-meta"]').innerText();
      console.log('  custom voice mp3 meta:', JSON.stringify(mp3Meta));
      assert.match(mp3Meta, /5\.[0-9] 秒/);
      assert.match(mp3Meta, /24 kHz 单声道 WAV/);
      await page.locator('.modal-close-inline').click();
      await page.waitForSelector('.settings-modal', { state: 'detached', timeout: 4000 });
    });

    await step('深色主题与空状态', async () => {
      await page.locator('.sidebar-foot-row .icon-btn').click();
      await page.waitForFunction(() => document.documentElement.dataset.theme === 'dark', null, { timeout: 3000 });
      await sleep(250);
      await shot(page, '10-chat-dark.png');
      await page.locator('.new-chat-btn').click();
      await page.waitForSelector('.empty-state', { timeout: 4000 });
      await shot(page, '11-empty-dark.png');
      await page.locator('.sidebar-foot-row .icon-btn').click();
      await page.waitForFunction(() => document.documentElement.dataset.theme === 'light', null, { timeout: 3000 });
    });

    await step('新对话、删除与撤销、切换历史、折叠侧边栏', async () => {
      await page.locator('.new-chat-btn').click();
      await sendText(page, '简短的新对话');
      await page.waitForFunction(
        () => {
          const els = document.querySelectorAll('.msg-assistant .markdown-body');
          const el = els[els.length - 1];
          return (el?.textContent || '').includes('好的，这是简短回复。');
        },
        null,
        { timeout: 10000 },
      );
      await waitStreamDone(page);
      assert.equal(await page.locator('.history-item').count(), 2);

      const activeItem = page.locator('.history-item.active');
      assert.match(await activeItem.innerText(), /简短的新对话/);
      await activeItem.hover();
      await activeItem.locator('.history-delete').click();
      await page.waitForFunction(() => document.querySelectorAll('.history-item').length === 1, null, { timeout: 4000 });
      await page.waitForSelector('.toast-action', { timeout: 3000 });
      await shot(page, '12-delete-undo.png');
      await page.locator('.toast-action').click();
      await page.waitForFunction(() => document.querySelectorAll('.history-item').length === 2, null, { timeout: 4000 });
      assert.match(await page.locator('.history-item.active').innerText(), /简短的新对话/);

      await page.locator('.history-item').filter({ hasText: '打个招呼' }).click();
      await page.waitForFunction(
        () => (document.querySelector('.msg-user-bubble')?.textContent || '').includes('打个招呼'),
        null,
        { timeout: 4000 },
      );
      await waitStreamDone(page);

      await page.locator('.sidebar-head .icon-btn').click();
      await page.waitForFunction(() => !!document.querySelector('.sidebar.sidebar-collapsed'), null, { timeout: 3000 });
      await sleep(300);
      await shot(page, '13-sidebar-collapsed.png');
      await page.locator('.topbar-sidebar-btn').click();
      await page.waitForFunction(() => !document.querySelector('.sidebar.sidebar-collapsed'), null, { timeout: 3000 });
    });

    assert.deepEqual(run1.pageErrors, [], `page errors in run 1: ${run1.pageErrors.join(' | ')}`);
    console.log(`Run 1 clean: ${passed} steps passed`);
  } catch (err) {
    try {
      await shot(page, 'failure-run1.png');
      console.log('--- visible toasts ---');
      console.log((await page.locator('.toast').allInnerTexts()).join('\n'));
      console.log('--- console html snippet ---');
      console.log((await page.locator('body').innerText()).slice(-1200));
    } catch {}
    throw err;
  } finally {
    try {
      await app.close();
    } catch (e) {
      console.log('app.close warning:', e.message);
    }
  }

  // ========================================================================
  // Run 4: computer mode (vision + tool calls + real app launch)
  // ========================================================================
  const calcBefore = new Set([...listPids('CalculatorApp.exe'), ...listPids('calc.exe')]);
  const run4 = await launchApp('computer', { config: { auto_speak: false }, fakeAudio: false });
  const app4 = run4.app;
  const page4 = run4.page;
  let newCalcPids = [];
  try {
    await waitEngineReady(page4);
    await step('电脑模式：确认弹窗、查看屏幕、操作电脑与步骤面板', async () => {
      await page4.waitForSelector('.empty-state', { timeout: 10000 });
      const btn = page4.locator('.computer-btn');
      assert.equal(await btn.getAttribute('aria-pressed'), 'false');
      assert.equal(await page4.locator('.computer-banner').count(), 0);

      // Confirm dialog appears before computer mode is enabled.
      await btn.click();
      await page4.waitForSelector('.computer-dialog', { timeout: 4000 });
      const dialogText = await page4.locator('.computer-dialog').innerText();
      assert.match(dialogText, /开启电脑模式/);
      assert.match(dialogText, /看屏幕/);
      assert.match(dialogText, /操作电脑/);
      assert.match(dialogText, /Ctrl\+Alt\+Esc/);
      await sleep(250);
      await shot(page4, '20-computer-dialog.png');
      // Escape cancels without enabling.
      await page4.keyboard.press('Escape');
      await page4.waitForSelector('.computer-dialog', { state: 'detached', timeout: 3000 });
      assert.equal(await btn.getAttribute('aria-pressed'), 'false');
      // Re-open and confirm.
      await btn.click();
      await page4.waitForSelector('.computer-dialog', { timeout: 4000 });
      await page4.locator('.computer-dialog-confirm').click();
      await page4.waitForSelector('.computer-dialog', { state: 'detached', timeout: 4000 });
      await page4.waitForSelector('.computer-banner', { timeout: 3000 });
      assert.equal(await btn.getAttribute('aria-pressed'), 'true');
      assert.match(await page4.locator('.computer-banner').innerText(), /DeepSeek 会查看屏幕并操作鼠标键盘/);
      assert.match(await page4.locator('.computer-banner').innerText(), /Ctrl\+Alt\+Esc 紧急停止/);
      assert.match(await page4.locator('.composer-hint-computer').innerText(), /屏幕截图会发送给 DeepSeek/);
      assert.match(await page4.locator('.composer-input').getAttribute('placeholder'), /看屏幕|操作电脑/);

      // Send a task: mock DeepSeek calls launch_app(calc) and type_text.
      await sendText(page4, '打开计算器并输入语聊电脑模式测试');
      await page4.waitForSelector('.computer-dock', { timeout: 10000 });
      await page4.waitForFunction(
        () => {
          const img = document.querySelector('.computer-dock-shot img');
          return !!img && (img.getAttribute('src') || '').startsWith('data:image/jpeg;base64,');
        },
        null,
        { timeout: 10000 },
      );
      assert.match(await page4.locator('.computer-dock').innerText(), /DeepSeek 正在操作电脑/);
      await sleep(120);
      await shot(page4, '21-computer-running.png');

      await page4.waitForFunction(
        () => {
          const els = document.querySelectorAll('.msg-assistant .markdown-body');
          const el = els[els.length - 1];
          return (el?.textContent || '').includes('电脑模式测试完成');
        },
        null,
        { timeout: 30000 },
      );
      await waitStreamDone(page4, 30000);
      const last = page4.locator('.msg-assistant').last();
      await last.locator('.computer-steps').waitFor({ timeout: 5000 });
      const stepsText = await last.locator('.computer-steps').innerText();
      console.log('  computer steps:', JSON.stringify(stepsText));
      assert.match(stepsText, /电脑操作/);
      assert.match(stepsText, /2 步/);
      assert.match(stepsText, /打开 calc/);
      assert.match(stepsText, /输入文字/);
      assert.equal(await last.locator('.computer-step.is-done').count(), 2);
      assert.equal(await last.locator('.computer-step.is-error').count(), 0);
      assert.match(await last.locator('.msg-meta').innerText(), /电脑模式/);
      const doneText = await last.locator('.markdown-body').innerText();
      assert.match(doneText, /已经帮你打开计算器/);
      await page4.waitForSelector('.computer-dock', { state: 'detached', timeout: 5000 });
      await sleep(300);
      await shot(page4, '22-computer-done.png');

      // Verify the mock actually received screenshots + tools across rounds.
      const stats = await (await fetch(`http://127.0.0.1:${mockPort}/stats`)).json();
      const compReqs = stats.requests.filter((r) => r.has_tools && r.computer_prompt);
      console.log(
        '  computer mock requests:',
        compReqs.map((r) => ({ imgs: r.image_count, tools: r.tool_count, user: r.last_user.slice(0, 24) })),
      );
      assert.equal(compReqs.length, 3, 'expected 3 model rounds for computer mode');
      assert.deepEqual(compReqs.map((r) => r.image_count), [1, 2, 2]);
      assert.deepEqual(compReqs.map((r) => r.tool_count), [0, 1, 2]);
      assert.match(compReqs[0].last_user, /初始画面/);
      assert.equal(compReqs[0].thinking, false);

      // The real launch_app tool opened the Calculator app on this PC.
      await sleep(500);
      const calcAfter = new Set([...listPids('CalculatorApp.exe'), ...listPids('calc.exe')]);
      newCalcPids = [...calcAfter].filter((p) => !calcBefore.has(p));
      console.log('  new calculator pids:', newCalcPids);
      assert.ok(newCalcPids.length > 0, 'computer mode should have launched Calculator');

      // Turning computer mode off hides the banner.
      await btn.click();
      await page4.waitForSelector('.computer-banner', { state: 'detached', timeout: 3000 });
      assert.equal(await btn.getAttribute('aria-pressed'), 'false');
    });

    await step('电脑模式多鼠标并发：4 路子鼠标同时移动、主鼠标 + 虚拟指针浮层与 40 路上限', async () => {
      await page4.locator('.new-chat-btn').click();
      await page4.waitForSelector('.empty-state', { timeout: 4000 });
      const btn = page4.locator('.computer-btn');
      await btn.click();
      await page4.waitForSelector('.computer-dialog', { timeout: 4000 });
      const dialogText = await page4.locator('.computer-dialog').innerText();
      assert.match(dialogText, /40 路鼠标并发/);
      assert.match(dialogText, /1 个主鼠标 \+ 39 个虚拟子鼠标/);
      await page4.locator('.computer-dialog-confirm').click();
      await page4.waitForSelector('.computer-dialog', { state: 'detached', timeout: 4000 });
      await page4.waitForSelector('.computer-banner', { timeout: 3000 });

      await sendText(page4, '多鼠标并发测试');
      await page4.waitForSelector('.computer-dock', { timeout: 10000 });
      await page4.waitForFunction(() => document.querySelectorAll('.computer-dock-mouse.sub').length === 4, null, { timeout: 10000 });
      const dockText = await page4.locator('.computer-dock').innerText();
      console.log('  multi-mouse dock:', JSON.stringify(dockText));
      assert.match(dockText, /主 1 \+ 子 4/);
      assert.match(dockText, /40 路/);
      assert.equal(await page4.locator('.computer-dock-mouse.main').count(), 1);
      const mouseLabels = await page4.locator('.computer-dock-mouse').allInnerTexts();
      for (const label of ['主', '子1', '子2', '子3', '子4']) {
        assert.ok(mouseLabels.includes(label), `missing ${label} in ${JSON.stringify(mouseLabels)}`);
      }
      await sleep(320);
      await shot(page4, '23-multi-mouse.png');
      let overlay = null;
      for (let attempt = 0; attempt < 30; attempt += 1) {
        overlay = await app4.evaluate(async ({ BrowserWindow }) => {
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
            return {
              ...info,
              visible: win.isVisible(),
              alwaysOnTop: win.isAlwaysOnTop(),
              focusable: win.isFocusable(),
              bounds: win.getBounds(),
            };
          } catch (err) {
            return { error: String(err) };
          }
        });
        if (overlay && overlay.count === 4) break;
        await sleep(120);
      }
      console.log('  desktop mouse overlay:', JSON.stringify(overlay));
      assert.ok(overlay, 'Electron mouse overlay window should exist');
      assert.equal(overlay.error, undefined, `mouse overlay error: ${overlay.error}`);
      assert.equal(overlay.count, 4);
      assert.deepEqual(overlay.labels.slice().sort(), ['子1', '子2', '子3', '子4'].sort());
      assert.equal(overlay.visible, true);
      assert.equal(overlay.alwaysOnTop, true);
      assert.equal(overlay.focusable, false);

      await page4.waitForFunction(
        () => {
          const els = document.querySelectorAll('.msg-assistant .markdown-body');
          const el = els[els.length - 1];
          return (el?.textContent || '').includes('多鼠标并发完成');
        },
        null,
        { timeout: 30000 },
      );
      await waitStreamDone(page4, 30000);
      const last = page4.locator('.msg-assistant').last();
      await last.locator('.computer-steps').waitFor({ timeout: 5000 });
      const stepsText = await last.locator('.computer-steps').innerText();
      console.log('  multi-mouse steps:', JSON.stringify(stepsText));
      assert.match(stepsText, /多鼠标并发/);
      assert.match(stepsText, /4 路/);
      assert.match(stepsText, /查看鼠标通道/);
      assert.equal(await last.locator('.computer-step.is-done').count(), 2);
      assert.equal(await last.locator('.computer-step.is-error').count(), 0);
      await page4.waitForSelector('.computer-dock', { state: 'detached', timeout: 5000 });

      const stats = await (await fetch(`http://127.0.0.1:${mockPort}/stats`)).json();
      const mmReq = [...stats.requests]
        .reverse()
        .find((r) => r.computer_prompt && r.tool_count === 0 && Array.isArray(r.tool_names) && r.tool_names.includes('multi_mouse'));
      assert.ok(mmReq, 'multi_mouse tool schema should be sent to the model');
      assert.ok(mmReq.tool_names.includes('mouse_channels'));
      assert.equal(mmReq.tool_names.length, 12);
    });
    assert.deepEqual(run4.pageErrors, [], `page errors in run 4: ${run4.pageErrors.join(' | ')}`);
  } catch (err) {
    try {
      await shot(page4, 'failure-run4.png');
      console.log('--- run4 toasts ---');
      console.log((await page4.locator('.toast').allInnerTexts()).join('\n'));
      console.log('--- run4 body ---');
      console.log((await page4.locator('body').innerText()).slice(-1200));
    } catch {}
    throw err;
  } finally {
    try {
      await app4.close();
    } catch (e) {
      console.log('app4.close warning:', e.message);
    }
    for (const pid of newCalcPids) killPid(pid);
  }

  // ========================================================================
  // Run 3: hands-free barge-in (speak while the assistant is thinking/speaking)
  // ========================================================================
  const run3 = await launchApp('barge', { config: { call_barge_in: true } });
  const app3 = run3.app;
  const page3 = run3.page;
  try {
    await waitEngineReady(page3);
    await step('语音通话免点击打断（barge-in）：直接开口即可中断助手并继续提问', async () => {
      const beforeUsers = await page3.locator('.msg-user-bubble').count();
      await page3.locator('.call-btn').click();
      await page3.waitForSelector('.voice-call[data-phase="listening"]', { timeout: 15000 });
      assert.equal(await page3.locator('.voice-call').getAttribute('data-barge-in'), 'on');
      await page3.waitForFunction(
        (n) => document.querySelectorAll('.msg-user-bubble').length > n,
        beforeUsers,
        { timeout: 30000 },
      );
      await page3.waitForFunction(
        () => ['thinking', 'speaking'].includes(document.querySelector('.voice-call')?.getAttribute('data-phase') || ''),
        null,
        { timeout: 15000 },
      );
      // No click at all: the looping fake mic speech must trigger barge-in by itself.
      await page3.waitForFunction(
        () => (document.querySelector('.voice-call-notice')?.textContent || '').includes('已打断'),
        null,
        { timeout: 20000 },
      );
      assert.equal(await page3.locator('.voice-call').getAttribute('data-phase'), 'listening');
      assert.equal(await page3.locator('.voice-call-primary-action').isDisabled(), false);
      await sleep(150);
      await shot(page3, '19-voice-call-bargein.png');
      // The barge-in utterance is kept and sent as the next user turn.
      await page3.waitForFunction(
        (n) => document.querySelectorAll('.msg-user-bubble').length > n,
        beforeUsers + 1,
        { timeout: 25000 },
      );
      await page3.waitForFunction(
        () => ['thinking', 'speaking'].includes(document.querySelector('.voice-call')?.getAttribute('data-phase') || ''),
        null,
        { timeout: 15000 },
      );
      await page3.keyboard.press('Escape');
      await page3.waitForSelector('.voice-call', { state: 'detached', timeout: 5000 });
    });
    assert.deepEqual(run3.pageErrors, [], `page errors in run 3: ${run3.pageErrors.join(' | ')}`);
  } catch (err) {
    try {
      await shot(page3, 'failure-run3.png');
      console.log('--- run3 body ---');
      console.log((await page3.locator('body').innerText()).slice(-1200));
    } catch {}
    throw err;
  } finally {
    try {
      await app3.close();
    } catch (e) {
      console.log('app3.close warning:', e.message);
    }
  }

  // ========================================================================
  // Run 2: first-run API key dialog flow & clearing the key
  // ========================================================================
  const run2 = await launchApp('fresh', { config: null });
  const app2 = run2.app;
  const page2 = run2.page;
  try {
    await step('首次启动：自动弹出 API Key 引导并保存', async () => {
      await page2.waitForSelector('.key-dialog', { timeout: 60000 });
      await page2.waitForSelector('.empty-state', { timeout: 10000 });
      assert.equal(await page2.locator('.notice-key').count(), 1);
      await shot(page2, '14-key-dialog.png');
      await page2.locator('#key-dialog-input').fill('sk-fresh-e2e-1234');
      await page2.locator('.key-dialog .btn-primary').click();
      await page2.waitForSelector('.key-dialog', { state: 'detached', timeout: 8000 });
      await page2.waitForSelector('.notice-key', { state: 'detached', timeout: 4000 });
    });

    await step('设置中清除 Key 后，点击建议卡片再次引导配置', async () => {
      await page2.locator('.foot-btn').click();
      await page2.waitForSelector('.settings-modal', { timeout: 5000 });
      const status = await page2.locator('.key-status.ok').innerText();
      assert.match(status, /••••1234/);
      await page2.locator('.link-danger').click();
      await page2.locator('.inline-confirm .btn-danger').click();
      await page2.waitForSelector('.key-status.missing', { timeout: 5000 });
      await shot(page2, '15-settings-key-cleared.png');
      await page2.locator('.modal-close-inline').click();
      await page2.waitForSelector('.settings-modal', { state: 'detached', timeout: 4000 });
      await page2.locator('.suggestion-card').first().click();
      await page2.waitForSelector('.key-dialog', { timeout: 4000 });
      await shot(page2, '16-key-dialog-again.png');
      await page2.getByRole('button', { name: '稍后再说' }).click();
      await page2.waitForSelector('.key-dialog', { state: 'detached', timeout: 4000 });
    });

    await waitEngineReady(page2);
    await shot(page2, '17-empty-ready-light.png');
    assert.deepEqual(run2.pageErrors, [], `page errors in run 2: ${run2.pageErrors.join(' | ')}`);
  } catch (err) {
    try {
      await shot(page2, 'failure-run2.png');
      console.log('--- run2 body ---');
      console.log((await page2.locator('body').innerText()).slice(-1200));
    } catch {}
    throw err;
  } finally {
    try {
      await app2.close();
    } catch (e) {
      console.log('app2.close warning:', e.message);
    }
  }
}

let exitCode = 0;
try {
  await main();
  console.log(`\nALL E2E STEPS PASSED (${passed})`);
} catch (err) {
  console.error('\nE2E FAILED:', err?.message || err);
  exitCode = 1;
} finally {
  try {
    mock?.kill();
  } catch {}
  await sleep(400);
  if (exitCode === 0) {
    console.log('screenshots saved in', shotDir);
  }
}
process.exit(exitCode);