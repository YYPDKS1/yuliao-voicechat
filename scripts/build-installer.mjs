// Builds release/VoiceChat-Setup-<version>.exe with Inno Setup 7 (x64 compiler).
// The Breeze TTS 2 payload makes the app ~4.2 GB, which exceeds NSIS's 2 GB mmap
// limit; Inno Setup 6.5+ supports single installers up to nearly 4 GB.

import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const pkg = JSON.parse(fs.readFileSync(path.join(root, 'package.json'), 'utf8'));
const issPath = path.join(root, 'scripts', 'build-installer.iss');
const unpacked = path.join(root, 'release', 'win-unpacked');

if (!fs.existsSync(path.join(unpacked, 'VoiceChat.exe'))) {
  console.error('release/win-unpacked/VoiceChat.exe not found. Run "npx electron-builder --win dir --x64" first.');
  process.exit(1);
}

const iss = fs.readFileSync(issPath, 'utf8');
if (!iss.includes(`#define MyAppVersion "${pkg.version}"`)) {
  console.error(`scripts/build-installer.iss version does not match package.json (${pkg.version}).`);
  process.exit(1);
}

const candidates = [
  process.env.INNO_SETUP_ISCC,
  path.join(root, 'build', 'innosetup', 'ISCC.exe'),
  'C:\\Program Files (x86)\\Inno Setup 7\\ISCC.exe',
  'C:\\Program Files\\Inno Setup 7\\ISCC.exe',
  'C:\\Program Files (x86)\\Inno Setup 6\\ISCC.exe',
  'C:\\Program Files\\Inno Setup 6\\ISCC.exe',
].filter(Boolean);
const iscc = candidates.find((p) => fs.existsSync(p));
if (!iscc) {
  console.error('ISCC.exe (Inno Setup 6.5+ / 7) not found. Set INNO_SETUP_ISCC or install Inno Setup into build\\innosetup.');
  process.exit(1);
}

console.log(`[installer] compiler: ${iscc}`);
const r = spawnSync(iscc, [issPath], { cwd: root, stdio: 'inherit' });
if (r.status !== 0) {
  console.error(`[installer] ISCC failed with exit code ${r.status}`);
  process.exit(r.status || 1);
}

const out = path.join(root, 'release', `VoiceChat-Setup-${pkg.version}.exe`);
if (!fs.existsSync(out)) {
  console.error(`[installer] expected output missing: ${out}`);
  process.exit(1);
}
const mb = (fs.statSync(out).size / (1024 * 1024)).toFixed(1);
console.log(`[installer] built ${out} (${mb} MB)`);