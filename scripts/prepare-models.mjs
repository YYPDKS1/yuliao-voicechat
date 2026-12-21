// Stages the runtime-essential local speech assets for packaging:
//   packaging/models  -> SenseVoice ASR files + Breeze TTS 2 Q8_0 GGUF model
//   packaging/breeze  -> Breeze TTS 2 C++/Vulkan server runtime (breeze-server.exe + libbreeze.dll)
// The shipped installer only carries what the backend actually loads.

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const srcModels = path.join(root, 'backend', 'models');
const dstModels = path.join(root, 'packaging', 'models');
const srcBreeze = path.join(root, 'backend', 'breeze');
const dstBreeze = path.join(root, 'packaging', 'breeze');

const SENSE_VOICE = 'sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17';
const BREEZE_MODEL = 'breeze-tts-2-q8_0.gguf';
const BREEZE_RUNTIME_FILES = ['breeze-server.exe', 'libbreeze.dll', 'LICENSE', 'THIRD_PARTY_NOTICES.txt'];

function dirSize(dir) {
  let total = 0;
  const stack = [dir];
  while (stack.length) {
    const current = stack.pop();
    for (const entry of fs.readdirSync(current, { withFileTypes: true })) {
      const full = path.join(current, entry.name);
      if (entry.isDirectory()) stack.push(full);
      else if (entry.isFile()) total += fs.statSync(full).size;
    }
  }
  return total;
}

const mb = (bytes) => `${(bytes / 1024 / 1024).toFixed(1)} MB`;

function requireFile(file, hint) {
  if (!fs.existsSync(file)) {
    console.error(`[prepare-models] missing ${file}${hint ? ` (${hint})` : ''}`);
    process.exit(1);
  }
}

console.log('[prepare-models] staging SenseVoice + Breeze TTS 2 assets ...');

// ---- Models
fs.rmSync(dstModels, { recursive: true, force: true });
fs.mkdirSync(dstModels, { recursive: true });

const senseSrc = path.join(srcModels, SENSE_VOICE);
const senseDst = path.join(dstModels, SENSE_VOICE);
fs.mkdirSync(senseDst, { recursive: true });
for (const file of ['model.int8.onnx', 'tokens.txt', 'LICENSE']) {
  const from = path.join(senseSrc, file);
  requireFile(from);
  fs.copyFileSync(from, path.join(senseDst, file));
}
console.log(`[prepare-models] ${SENSE_VOICE}: ${mb(dirSize(senseDst))}`);

const ggufFrom = path.join(srcModels, BREEZE_MODEL);
requireFile(ggufFrom, 'run scripts/fetch-breeze-model.mjs or copy the Q8_0 GGUF into backend/models');
const ggufTo = path.join(dstModels, BREEZE_MODEL);
console.log(`[prepare-models] copying ${BREEZE_MODEL} (${mb(fs.statSync(ggufFrom).size)}) ...`);
fs.copyFileSync(ggufFrom, ggufTo);
console.log(`[prepare-models] ${BREEZE_MODEL}: ${mb(fs.statSync(ggufTo).size)}`);

// ---- Breeze runtime
fs.rmSync(dstBreeze, { recursive: true, force: true });
fs.mkdirSync(dstBreeze, { recursive: true });
for (const file of BREEZE_RUNTIME_FILES) {
  const from = path.join(srcBreeze, file);
  requireFile(from);
  fs.copyFileSync(from, path.join(dstBreeze, file));
}
const presetVoicesSrc = path.join(srcBreeze, 'preset-voices');
if (!fs.existsSync(presetVoicesSrc) || !fs.statSync(presetVoicesSrc).isDirectory()) {
  console.error('[prepare-models] missing backend/breeze/preset-voices (run tools/build_preset_voices.py)');
  process.exit(1);
}
const presetVoiceFiles = fs.readdirSync(presetVoicesSrc).filter((f) => f.endsWith('.breeze'));
if (presetVoiceFiles.length < 12) {
  console.error(`[prepare-models] expected at least 12 preset voice anchors, found ${presetVoiceFiles.length}`);
  process.exit(1);
}
fs.mkdirSync(path.join(dstBreeze, 'preset-voices'), { recursive: true });
for (const file of presetVoiceFiles) {
  fs.copyFileSync(path.join(presetVoicesSrc, file), path.join(dstBreeze, 'preset-voices', file));
}
console.log(`[prepare-models] breeze runtime: ${mb(dirSize(dstBreeze))} (${presetVoiceFiles.length} preset voice anchors)`);

const total = dirSize(path.join(root, 'packaging'));
console.log(`[prepare-models] done. packaging assets total: ${mb(total)}`);