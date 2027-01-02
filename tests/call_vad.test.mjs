// Deterministic unit tests for the full-duplex CallVad state machine.
// Run:
//   node_modules/.bin/tsc src/lib/callVad.ts --ignoreConfig --target ES2022 --module ES2022 --outDir build/vad-test --skipLibCheck
//   node tests/call_vad.test.mjs
import assert from 'node:assert/strict';
import { CallVad } from '../build/vad-test/callVad.js';

const SR = 48000;
const BLOCK = 1024;
const BLOCK_MS = (BLOCK / SR) * 1000;

function block(rms, phase = { p: 0 }) {
  const out = new Float32Array(BLOCK);
  const amp = rms * Math.SQRT2;
  for (let i = 0; i < BLOCK; i++) {
    out[i] = amp * Math.sin(phase.p + (2 * Math.PI * 220 * i) / SR);
  }
  phase.p = (phase.p + (2 * Math.PI * 220 * BLOCK) / SR) % (Math.PI * 2);
  return out;
}

function silence(rms = 0.0005) {
  return new Float32Array(BLOCK).fill(rms === 0 ? 0 : rms * Math.SQRT2 * 0.7071);
}

function collect(vad, blocks, startMs) {
  const events = [];
  let t = startMs;
  const eventsAt = [];
  for (const b of blocks) {
    const frame = vad.process(b, t);
    for (const ev of frame.events) {
      events.push(ev);
      eventsAt.push({ ev, t });
    }
    t += BLOCK_MS;
  }
  return { events, eventsAt, endMs: t };
}

function repeat(blockFactory, n) {
  const arr = [];
  for (let i = 0; i < n; i++) arr.push(blockFactory(i));
  return arr;
}

let passed = 0;
function test(name, fn) {
  fn();
  passed += 1;
  console.log('PASS ', name);
}

test('普通聆听：预录不丢开头，停顿后产出完整语音', () => {
  const vad = new CallVad({ sampleRate: SR });
  vad.setMode('turn', 0);
  let t = 0;
  const events = [];
  // 12 blocks (~256ms) leading silence
  for (let i = 0; i < 12; i++) {
    events.push(...vad.process(silence(0), t).events);
    t += BLOCK_MS;
  }
  assert.equal(events.length, 0);
  // 14 blocks (~300ms) speech at RMS 0.05
  const speechBlocks = 14;
  for (let i = 0; i < speechBlocks; i++) {
    events.push(...vad.process(block(0.05), t).events);
    t += BLOCK_MS;
  }
  // no trailing silence yet => no utterance
  assert.equal(events.length, 0);
  assert.equal(vad.isCapturing(), true);
  // 40 blocks of silence (~850ms) => utterance
  for (let i = 0; i < 40 && events.length === 0; i++) {
    events.push(...vad.process(silence(0), t).events);
    t += BLOCK_MS;
  }
  assert.equal(events.length, 1);
  const ev = events[0];
  assert.equal(ev.type, 'utterance');
  assert.equal(ev.bargeIn, false);
  assert.ok(ev.speechMs >= 280 && ev.speechMs <= 340, `speechMs=${ev.speechMs}`);
  assert.ok(ev.samples.length > speechBlocks * BLOCK, 'pre-roll should be included');
  assert.ok(ev.samples.length < (speechBlocks + 60) * BLOCK, 'leading silence should be bounded by pre-roll');
  assert.ok(ev.durationMs > 280 && ev.durationMs < 1600, `durationMs=${ev.durationMs}`);
});

test('全双工打断：软音量短促「停」100ms 内触发并保留预录', () => {
  const vad = new CallVad({ sampleRate: SR });
  vad.setMode('barge', 0);
  let t = 0;
  const events = [];
  // cooldown + ambient
  for (let i = 0; i < 10; i++) {
    events.push(...vad.process(silence(0), t).events);
    t += BLOCK_MS;
  }
  const bargeAtStart = t;
  // Soft speech (RMS 0.016) — below the old 0.032 threshold!
  let bargeEventAt = -1;
  for (let i = 0; i < 7; i++) {
    const frame = vad.process(block(0.016), t);
    if (frame.events.some((e) => e.type === 'barge') && bargeEventAt < 0) bargeEventAt = t + BLOCK_MS;
    events.push(...frame.events);
    t += BLOCK_MS;
  }
  assert.ok(bargeEventAt > 0, 'barge should have triggered');
  const latency = bargeEventAt - bargeAtStart;
  assert.ok(latency >= 90 && latency <= 140, `barge latency=${latency.toFixed(1)}ms`);
  assert.equal(events.filter((e) => e.type === 'barge').length, 1);
  // finish speech then 650ms silence
  for (let i = 0; i < 38; i++) {
    events.push(...vad.process(silence(0), t).events);
    t += BLOCK_MS;
  }
  const utt = events.find((e) => e.type === 'utterance');
  assert.ok(utt, 'short 停 should still produce an utterance');
  assert.equal(utt.bargeIn, true);
  assert.ok(utt.speechMs >= 120);
});

test('普通聆听中的短促噪声不会把采集锁死 45 秒', () => {
  const vad = new CallVad({ sampleRate: SR });
  vad.setMode('turn', 0);
  let t = 0;
  const events = [];
  // 4 speech blocks (~85ms) — enough to start capture, below minSpeechMs 120
  for (let i = 0; i < 4; i++) {
    events.push(...vad.process(block(0.04), t).events);
    t += BLOCK_MS;
  }
  assert.equal(vad.isCapturing(), true);
  // trailing silence should end capture with too_short in < 1s (not 45s)
  const startSilence = t;
  for (let i = 0; i < 45 && events.length === 0; i++) {
    events.push(...vad.process(silence(0), t).events);
    t += BLOCK_MS;
  }
  assert.ok(events.length === 1, 'capture should close on trailing silence');
  assert.equal(events[0].type, 'too_short');
  assert.equal(events[0].bargeIn, false);
  assert.ok(t - startSilence < 800, `closed after ${(t - startSilence).toFixed(0)}ms`);
  assert.equal(vad.isCapturing(), false);
  // next real speech works normally
  for (let i = 0; i < 12; i++) {
    events.push(...vad.process(block(0.05), t).events);
    t += BLOCK_MS;
  }
  for (let i = 0; i < 45 && !events.some((e) => e.type === 'utterance'); i++) {
    events.push(...vad.process(silence(0), t).events);
    t += BLOCK_MS;
  }
  assert.ok(events.some((e) => e.type === 'utterance' && e.bargeIn === false));
});

test('打断后只发了 105ms 就停：给出 too_short 并自动释放采集', () => {
  const vad = new CallVad({ sampleRate: SR });
  vad.setMode('barge', 0);
  let t = 0;
  const events = [];
  for (let i = 0; i < 6; i++) {
    events.push(...vad.process(silence(0), t).events);
    t += BLOCK_MS;
  }
  // 5 blocks = 106.7ms: >= bargeTrigger 100, < minSpeech 120
  for (let i = 0; i < 5; i++) {
    events.push(...vad.process(block(0.05), t).events);
    t += BLOCK_MS;
  }
  assert.ok(events.some((e) => e.type === 'barge'));
  for (let i = 0; i < 40 && events.length < 2; i++) {
    events.push(...vad.process(silence(0), t).events);
    t += BLOCK_MS;
  }
  const finalEv = events.find((e) => e.type !== 'barge');
  assert.equal(finalEv?.type, 'too_short');
  assert.equal(finalEv?.bargeIn, true);
  assert.equal(vad.isCapturing(), false);
});

test('环境底噪自适应：持续噪声不误触发，稍高语音能触发', () => {
  const vad = new CallVad({ sampleRate: SR });
  vad.setMode('barge', 0);
  let t = 0;
  const events = [];
  // steady noise at RMS 0.006 for 2 seconds (above old noise floor)
  for (let i = 0; i < 100; i++) {
    events.push(...vad.process(block(0.006).fill(0.006), t).events);
    t += BLOCK_MS;
  }
  assert.equal(events.length, 0, `noise should not barge: ${JSON.stringify(events)}`);
  const floor = vad.getNoiseFloor();
  assert.ok(floor > 0.0045 && floor <= 0.012, `floor=${floor}`);
  // speech at 0.03 should cross max(0.0085, floor*2.2)
  let triggered = false;
  for (let i = 0; i < 8; i++) {
    if (vad.process(block(0.03), t).events.some((e) => e.type === 'barge')) triggered = true;
    t += BLOCK_MS;
  }
  assert.equal(triggered, true);
});

test('打断采集中途切到 turn 模式：仍保留同一段插话并标记 bargeIn', () => {
  const vad = new CallVad({ sampleRate: SR });
  vad.setMode('barge', 0);
  let t = 0;
  const events = [];
  for (let i = 0; i < 6; i++) {
    events.push(...vad.process(silence(0), t).events);
    t += BLOCK_MS;
  }
  for (let i = 0; i < 10; i++) {
    events.push(...vad.process(block(0.05), t).events);
    t += BLOCK_MS;
  }
  assert.ok(events.some((e) => e.type === 'barge'));
  assert.equal(vad.isCapturing(), true);
  // Simulate TTS finishing while user is still speaking
  vad.setMode('turn', t);
  for (let i = 0; i < 40; i++) {
    events.push(...vad.process(silence(0), t).events);
    t += BLOCK_MS;
  }
  const utt = events.find((e) => e.type === 'utterance');
  assert.ok(utt);
  assert.equal(utt.bargeIn, true);
  assert.ok(utt.speechMs >= 200);
});

test('flush 立即结束当前语音', () => {
  const vad = new CallVad({ sampleRate: SR });
  vad.setMode('turn', 0);
  let t = 0;
  for (let i = 0; i < 12; i++) {
    vad.process(block(0.05), t);
    t += BLOCK_MS;
  }
  assert.equal(vad.isCapturing(), true);
  const evs = vad.flush(t);
  assert.equal(evs.length, 1);
  assert.equal(evs[0].type, 'utterance');
  assert.equal(vad.isCapturing(), false);
});

test('pause 清空缓冲，恢复后重新聆听', () => {
  const vad = new CallVad({ sampleRate: SR });
  vad.setMode('turn', 0);
  let t = 0;
  for (let i = 0; i < 10; i++) {
    vad.process(block(0.05), t);
    t += BLOCK_MS;
  }
  assert.equal(vad.isCapturing(), true);
  vad.setMode('paused', t);
  assert.equal(vad.isCapturing(), false);
  assert.deepEqual(vad.process(block(0.05), t).events, []);
  vad.setMode('turn', t);
  const events = [];
  for (let i = 0; i < 12; i++) {
    events.push(...vad.process(block(0.05), t).events);
    t += BLOCK_MS;
  }
  for (let i = 0; i < 40 && !events.some((e) => e.type === 'utterance'); i++) {
    events.push(...vad.process(silence(0), t).events);
    t += BLOCK_MS;
  }
  assert.ok(events.some((e) => e.type === 'utterance'));
});

console.log(`\nCALL VAD TESTS PASSED: ${passed} tests`);
