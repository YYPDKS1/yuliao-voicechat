// Downloads the Breeze TTS 2 runtime (Windows x64 Vulkan build) and the Q8_0 GGUF model,
// verifies the model SHA-256 and stages the runtime files into backend/breeze.
// Model download goes through the ModelScope mirror (more reliable in mainland China).

import { createHash } from 'node:crypto';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { Readable, Transform } from 'node:stream';
import { pipeline } from 'node:stream/promises';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const breezeDir = path.join(root, 'backend', 'breeze');
const modelsDir = path.join(root, 'backend', 'models');
const buildDir = path.join(root, 'build');

const RUNTIME_URL =
  'https://github.com/HoppouAI/Breeze-TTS-2.cpp/releases/download/v0.1.7/breeze-tts-2-v0.1.7-windows-x64-vulkan.zip';
const RUNTIME_DIR_NAME = 'breeze-tts-2-v0.1.7-windows-x64-vulkan';
const RUNTIME_FILES = ['breeze-server.exe', 'libbreeze.dll', 'LICENSE', 'THIRD_PARTY_NOTICES.txt'];
const MODEL_FILE = 'breeze-tts-2-q8_0.gguf';
const MODEL_URL =
  'https://modelscope.cn/api/v1/models/tardigrade4ai/Breeze-TTS-2.cpp/repo?Revision=master&FilePath=breeze-tts-2-q8_0.gguf';
const MODEL_SHA256 = 'a02bcc4b69b0601032727f8040c4942149b1b73aa0f69022fe5aaa6a8f0ef879';

async function download(url, dest, label) {
  console.log(`[breeze] downloading ${label} ...`);
  const res = await fetch(url, { redirect: 'follow' });
  if (!res.ok || !res.body) throw new Error(`download failed ${res.status} for ${url}`);
  const total = Number(res.headers.get('content-length') || 0);
  const hash = createHash('sha256');
  let received = 0;
  let lastReport = 0;
  const tmp = `${dest}.part`;
  fs.mkdirSync(path.dirname(dest), { recursive: true });
  const meter = new Transform({
    transform(chunk, _enc, cb) {
      hash.update(chunk);
      received += chunk.length;
      if (received - lastReport >= 256 * 1024 * 1024) {
        lastReport = received;
        const pct = total ? ` (${((received / total) * 100).toFixed(0)}%)` : '';
        console.log(`[breeze]   ${label}: ${(received / 1024 / 1024).toFixed(0)} MB${pct}`);
      }
      cb(null, chunk);
    },
  });
  await pipeline(Readable.fromWeb(res.body), meter, fs.createWriteStream(tmp));
  fs.renameSync(tmp, dest);
  return { sha256: hash.digest('hex'), size: received };
}

async function sha256File(file) {
  const hash = createHash('sha256');
  for await (const chunk of fs.createReadStream(file)) hash.update(chunk);
  return hash.digest('hex');
}

async function main() {
  const force = process.argv.includes('--force');
  fs.mkdirSync(buildDir, { recursive: true });

  // ---- Runtime
  const serverExe = path.join(breezeDir, 'breeze-server.exe');
  const runtimeReady = fs.existsSync(serverExe) && RUNTIME_FILES.every((f) => fs.existsSync(path.join(breezeDir, f)));
  if (!runtimeReady || force) {
    const zipPath = path.join(buildDir, 'breeze-runtime.zip');
    if (!fs.existsSync(zipPath) || force) {
      await download(RUNTIME_URL, zipPath, 'Breeze-TTS-2.cpp v0.1.7 Windows runtime');
    }
    const extractDir = path.join(buildDir, 'breeze-runtime');
    fs.rmSync(extractDir, { recursive: true, force: true });
    const result = spawnSync(
      'powershell.exe',
      ['-NoProfile', '-Command', `Expand-Archive -LiteralPath '${zipPath}' -DestinationPath '${extractDir}' -Force`],
      { stdio: 'inherit' },
    );
    if (result.status !== 0) throw new Error('failed to extract runtime zip');
    let src = path.join(extractDir, RUNTIME_DIR_NAME);
    if (!fs.existsSync(src)) {
      const dirs = fs.readdirSync(extractDir, { withFileTypes: true }).filter((d) => d.isDirectory());
      if (dirs.length !== 1) throw new Error(`unexpected runtime archive layout in ${extractDir}`);
      src = path.join(extractDir, dirs[0].name);
    }
    fs.mkdirSync(breezeDir, { recursive: true });
    for (const file of RUNTIME_FILES) {
      const from = path.join(src, file);
      if (!fs.existsSync(from)) throw new Error(`runtime archive missing ${file}`);
      fs.copyFileSync(from, path.join(breezeDir, file));
    }
    console.log(`[breeze] runtime installed to ${breezeDir}`);
  } else {
    console.log('[breeze] runtime already present, skipping runtime download');
  }

  // ---- Model
  const modelPath = path.join(modelsDir, MODEL_FILE);
  let needModel = force || !fs.existsSync(modelPath);
  if (!needModel) {
    console.log('[breeze] verifying existing model SHA-256 ...');
    needModel = (await sha256File(modelPath)) !== MODEL_SHA256;
  }
  if (needModel) {
    const dl = await download(MODEL_URL, modelPath, MODEL_FILE);
    if (dl.sha256 !== MODEL_SHA256) {
      fs.rmSync(modelPath, { force: true });
      throw new Error(`SHA-256 mismatch for ${MODEL_FILE}: got ${dl.sha256}`);
    }
    console.log(`[breeze] model verified: ${(dl.size / 1024 / 1024).toFixed(1)} MB, sha256=${dl.sha256}`);
  } else {
    console.log('[breeze] model already present and verified, skipping download');
  }
  console.log('[breeze] ready: backend/breeze + backend/models/' + MODEL_FILE);
}

main().catch((err) => {
  console.error('[breeze] failed:', err?.message || err);
  process.exitCode = 1;
});