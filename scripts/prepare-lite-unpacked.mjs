// Creates release/win-unpacked-lite from release/win-unpacked:
// a runnable app bundle without the multi-GB local speech models.
// The lite app downloads Breeze TTS 2 / SenseVoice on demand into the user's data folder.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const src = path.join(root, 'release', 'win-unpacked');
const dst = path.join(root, 'release', 'win-unpacked-lite');

if (!fs.existsSync(path.join(src, 'VoiceChat.exe'))) {
  console.error('release/win-unpacked/VoiceChat.exe not found. Run "npx electron-builder --win dir --x64" first.');
  process.exit(1);
}

const skipDirs = new Set([path.join(src, 'resources', 'models')]);
const skipFiles = new Set([
  path.join(src, 'resources', 'breeze', 'breeze-server.exe'),
  path.join(src, 'resources', 'breeze', 'libbreeze.dll'),
]);

console.log('[lite] preparing', dst);
const t0 = Date.now();
fs.rmSync(dst, { recursive: true, force: true });
fs.mkdirSync(dst, { recursive: true });
let copiedFiles = 0;
fs.cpSync(src, dst, {
  recursive: true,
  filter: (source) => {
    const norm = path.normalize(source);
    if (skipDirs.has(norm) || skipFiles.has(norm)) return false;
    // Do not copy stale lite markers from the source tree (never present in full, but be safe).
    if (norm === path.join(src, 'resources', 'lite.flag')) return false;
    try {
      if (fs.statSync(source).isFile()) copiedFiles += 1;
    } catch {
      /* ignore */
    }
    return true;
  },
});

const resources = path.join(dst, 'resources');
fs.writeFileSync(path.join(resources, 'lite.flag'), 'lite\n', 'utf8');

const problems = [];
if (fs.existsSync(path.join(resources, 'models'))) problems.push('resources/models should not exist');
if (fs.existsSync(path.join(resources, 'breeze', 'breeze-server.exe'))) problems.push('breeze-server.exe should not exist');
if (fs.existsSync(path.join(resources, 'breeze', 'libbreeze.dll'))) problems.push('libbreeze.dll should not exist');
if (!fs.existsSync(path.join(resources, 'breeze', 'preset-voices'))) problems.push('preset-voices missing');
if (!fs.existsSync(path.join(resources, 'backend'))) problems.push('backend missing');
if (!fs.existsSync(path.join(resources, 'app.asar'))) problems.push('app.asar missing');
if (!fs.existsSync(path.join(dst, 'VoiceChat.exe'))) problems.push('VoiceChat.exe missing');
if (problems.length) {
  console.error('[lite] invalid bundle:', problems.join('; '));
  process.exit(1);
}

function dirSizeBytes(dir) {
  let total = 0;
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) total += dirSizeBytes(full);
    else if (entry.isFile()) total += fs.statSync(full).size;
  }
  return total;
}
const sizeMb = (dirSizeBytes(dst) / (1024 * 1024)).toFixed(1);
const secs = ((Date.now() - t0) / 1000).toFixed(1);
console.log(`[lite] built ${dst} (${sizeMb} MB, ${copiedFiles} files copied, ${secs}s)`);
