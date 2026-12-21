// Builds the standalone local backend executable with PyInstaller.
// Output: packaging/backend/voicechat-backend.exe (+ _internal/)

import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const python = path.join(root, '.venv', 'Scripts', 'python.exe');
const spec = path.join(root, 'scripts', 'voicechat-backend.spec');
const distDir = path.join(root, 'packaging');
const workDir = path.join(root, 'build', 'pyinstaller');
const outputDir = path.join(distDir, 'backend');
const exePath = path.join(outputDir, 'voicechat-backend.exe');

if (!fs.existsSync(python)) {
  console.error(`[build-backend] Python venv not found: ${python}`);
  process.exit(1);
}
if (!fs.existsSync(path.join(root, 'build', 'icon.ico'))) {
  console.error('[build-backend] build/icon.ico is missing. Run: .venv\\Scripts\\python.exe scripts\\make_icon.py');
  process.exit(1);
}

fs.rmSync(outputDir, { recursive: true, force: true });
fs.mkdirSync(workDir, { recursive: true });

console.log('[build-backend] running PyInstaller (this can take a minute) ...');
const result = spawnSync(
  python,
  [
    '-m',
    'PyInstaller',
    '--noconfirm',
    '--clean',
    '--distpath',
    distDir,
    '--workpath',
    workDir,
    spec,
  ],
  {
    cwd: root,
    stdio: 'inherit',
    env: { ...process.env, PYTHONUTF8: '1', PYTHONIOENCODING: 'utf-8' },
  },
);

if (result.status !== 0 || !fs.existsSync(exePath)) {
  console.error(`[build-backend] PyInstaller failed (exit ${result.status}).`);
  process.exit(result.status || 1);
}

const internalDir = path.join(outputDir, '_internal');
if (!fs.existsSync(internalDir)) {
  console.error('[build-backend] _internal directory missing from one-dir output.');
  process.exit(1);
}

let size = 0;
const stack = [outputDir];
while (stack.length) {
  const cur = stack.pop();
  for (const entry of fs.readdirSync(cur, { withFileTypes: true })) {
    const full = path.join(cur, entry.name);
    if (entry.isDirectory()) stack.push(full);
    else if (entry.isFile()) size += fs.statSync(full).size;
  }
}
console.log(`[build-backend] done: ${exePath} (${(size / 1024 / 1024).toFixed(1)} MB)`);