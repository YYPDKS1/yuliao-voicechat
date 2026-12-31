'use strict';

const { app, BrowserWindow, ipcMain, shell, session, Menu, nativeTheme, globalShortcut, screen, dialog } = require('electron');
const path = require('node:path');
const fs = require('node:fs');
const net = require('node:net');
const http = require('node:http');
const crypto = require('node:crypto');
const { spawn, spawnSync } = require('node:child_process');

// ---------------------------------------------------------------------------
// Identity & early configuration (must happen before app is ready)
// ---------------------------------------------------------------------------
app.setName('VoiceChat');
app.setAppUserModelId('com.yuliao.voicechat');

if (process.env.VOICECHAT_USER_DATA_DIR) {
  try {
    fs.mkdirSync(process.env.VOICECHAT_USER_DATA_DIR, { recursive: true });
    app.setPath('userData', process.env.VOICECHAT_USER_DATA_DIR);
  } catch (err) {
    console.error('Failed to apply VOICECHAT_USER_DATA_DIR:', err);
  }
}

// Let Web Audio attach a gesture-free AudioContext for streamed TTS playback.
app.commandLine.appendSwitch('autoplay-policy', 'no-user-gesture-required');

// End-to-end test helpers: fake microphone backed by a WAV file.
if (process.env.VOICECHAT_FAKE_AUDIO) {
  app.commandLine.appendSwitch('use-fake-device-for-media-stream');
  app.commandLine.appendSwitch('use-fake-ui-for-media-stream');
  const fakeAudio = process.env.VOICECHAT_FAKE_AUDIO;
  if (fs.existsSync(fakeAudio)) {
    app.commandLine.appendSwitch('use-file-for-fake-audio-capture', fakeAudio);
  }
}

const gotSingleInstanceLock = process.env.VOICECHAT_ALLOW_MULTI === '1' ? true : app.requestSingleInstanceLock();
if (!gotSingleInstanceLock) {
  app.quit();
}

// ---------------------------------------------------------------------------
// Paths & constants
// ---------------------------------------------------------------------------
const IS_DEV = !app.isPackaged;
const DEV_SERVER_URL = process.env.VITE_DEV_SERVER_URL || '';
const PROJECT_ROOT = path.join(__dirname, '..');
const USER_DATA = app.getPath('userData');
const DATA_DIR = process.env.VOICECHAT_DATA_DIR || path.join(USER_DATA, 'data');
const LOGS_DIR = path.join(USER_DATA, 'logs');
const LOG_FILE = path.join(LOGS_DIR, 'backend.log');
// Lite installer: models are not bundled; local speech models are downloaded on
// demand into the user data folder (one click in Settings -> Voice).
const BUNDLED_MODELS_DIR = IS_DEV ? path.join(PROJECT_ROOT, 'backend', 'models') : path.join(process.resourcesPath, 'models');
const BUNDLED_BREEZE_DIR = IS_DEV ? path.join(PROJECT_ROOT, 'backend', 'breeze') : path.join(process.resourcesPath, 'breeze');
const PRESET_VOICES_SRC = path.join(BUNDLED_BREEZE_DIR, 'preset-voices');
const PACKAGED_LITE =
  !IS_DEV &&
  (fs.existsSync(path.join(process.resourcesPath, 'lite.flag')) ||
    !fs.existsSync(path.join(BUNDLED_MODELS_DIR, 'breeze-tts-2-q8_0.gguf')) ||
    !fs.existsSync(path.join(BUNDLED_BREEZE_DIR, 'breeze-server.exe')));
const LITE_MODE = IS_DEV ? process.env.VOICECHAT_LITE === '1' : PACKAGED_LITE;
const LITE_MODELS_ROOT = process.env.VOICECHAT_LOCAL_MODELS_DIR || path.join(USER_DATA, 'local-models');
const MODELS_DIR = LITE_MODE
  ? process.env.VOICECHAT_MODELS_DIR || path.join(LITE_MODELS_ROOT, 'models')
  : process.env.VOICECHAT_MODELS_DIR || BUNDLED_MODELS_DIR;
const BREEZE_DIR = LITE_MODE
  ? process.env.VOICECHAT_BREEZE_DIR || path.join(LITE_MODELS_ROOT, 'breeze')
  : process.env.VOICECHAT_BREEZE_DIR || BUNDLED_BREEZE_DIR;

function prepareLiteModelDirs() {
  if (!LITE_MODE) return;
  try {
    fs.mkdirSync(MODELS_DIR, { recursive: true });
    fs.mkdirSync(BREEZE_DIR, { recursive: true });
    const presetDst = path.join(BREEZE_DIR, 'preset-voices');
    fs.mkdirSync(presetDst, { recursive: true });
    if (fs.existsSync(PRESET_VOICES_SRC)) {
      for (const name of fs.readdirSync(PRESET_VOICES_SRC)) {
        if (!name.endsWith('.breeze')) continue;
        const src = path.join(PRESET_VOICES_SRC, name);
        const dst = path.join(presetDst, name);
        try {
          if (!fs.existsSync(dst)) fs.copyFileSync(src, dst);
        } catch {
          /* best effort */
        }
      }
    }
    for (const name of ['LICENSE', 'THIRD_PARTY_NOTICES.txt']) {
      const src = path.join(BUNDLED_BREEZE_DIR, name);
      const dst = path.join(BREEZE_DIR, name);
      try {
        if (fs.existsSync(src) && !fs.existsSync(dst)) fs.copyFileSync(src, dst);
      } catch {
        /* best effort */
      }
    }
  } catch (err) {
    console.error('[lite] could not prepare local model folders:', err);
  }
}
const APP_VERSION = app.getVersion();

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// ---------------------------------------------------------------------------
// State
// ---------------------------------------------------------------------------
let mainWindow = null;
let backendChild = null;
let backendReadyPromise = Promise.resolve({ ok: false, error: '本地语音服务尚未启动。' });
let backendInfo = null;
let backendStopping = false;
let backendExitedUnexpected = false;
let quitting = false;
let logStream = null;
let recentLogLines = [];
let backendExitedFlag = false;
let backendSpawnError = '';
let currentToken = '';
let currentBaseUrl = '';
let currentPort = 0;

// ---------------------------------------------------------------------------
// Logging helpers
// ---------------------------------------------------------------------------
function ensureDirs() {
  for (const dir of [USER_DATA, DATA_DIR, LOGS_DIR]) {
    try {
      fs.mkdirSync(dir, { recursive: true });
    } catch (err) {
      console.error('mkdir failed:', dir, err);
    }
  }
}

function rotateBackendLog() {
  try {
    if (fs.existsSync(LOG_FILE) && fs.statSync(LOG_FILE).size > 5 * 1024 * 1024) {
      const prev = path.join(LOGS_DIR, 'backend.prev.log');
      if (fs.existsSync(prev)) fs.rmSync(prev, { force: true });
      fs.renameSync(LOG_FILE, prev);
    }
  } catch {
    /* ignore rotation errors */
  }
}

function pushLogChunk(chunk) {
  const text = chunk.toString('utf8');
  const lines = text.split(/\r?\n/).filter((l) => l.trim().length > 0);
  if (lines.length > 0) {
    recentLogLines.push(...lines);
    if (recentLogLines.length > 60) recentLogLines = recentLogLines.slice(-60);
  }
  try {
    if (logStream) logStream.write(text);
  } catch {
    /* ignore log write errors */
  }
}

function logTail() {
  return recentLogLines.slice(-4).join(' | ').slice(0, 600);
}

// ---------------------------------------------------------------------------
// Backend lifecycle
// ---------------------------------------------------------------------------
function findFreePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.unref();
    srv.on('error', reject);
    srv.listen(0, '127.0.0.1', () => {
      const addr = srv.address();
      const port = addr && typeof addr === 'object' ? addr.port : 0;
      srv.close(() => (port ? resolve(port) : reject(new Error('无法分配本地端口'))));
    });
  });
}

function checkHealth(port) {
  return new Promise((resolve) => {
    let settled = false;
    const done = (v) => {
      if (!settled) {
        settled = true;
        resolve(v);
      }
    };
    const req = http.get({ host: '127.0.0.1', port, path: '/health', timeout: 1000 }, (res) => {
      res.resume();
      done(res.statusCode === 200);
    });
    req.on('error', () => done(false));
    req.on('timeout', () => {
      req.destroy();
      done(false);
    });
  });
}

function resolveBackendLaunch() {
  if (IS_DEV) {
    const venvPython = path.join(PROJECT_ROOT, '.venv', 'Scripts', 'python.exe');
    const python = process.env.VOICECHAT_PYTHON || (fs.existsSync(venvPython) ? venvPython : 'python');
    const serverPy = path.join(PROJECT_ROOT, 'backend', 'server.py');
    if (!fs.existsSync(serverPy)) throw new Error(`找不到后端入口：${serverPy}`);
    return { command: python, prefixArgs: ['-u', serverPy], cwd: PROJECT_ROOT };
  }
  const exe = path.join(process.resourcesPath, 'backend', 'voicechat-backend.exe');
  if (!fs.existsSync(exe)) throw new Error(`找不到本地语音服务程序：${exe}`);
  return { command: exe, prefixArgs: [], cwd: path.dirname(exe) };
}

function stopBackend() {
  backendStopping = true;
  const child = backendChild;
  if (!child || child.exitCode !== null) return;
  // Kill the whole process tree first (backend also spawns breeze-server.exe);
  // killing only the backend would orphan the Breeze TTS child process.
  if (process.platform === 'win32' && child.pid) {
    try {
      spawnSync('taskkill', ['/pid', String(child.pid), '/T', '/F'], {
        windowsHide: true,
        stdio: 'ignore',
        timeout: 5000,
      });
    } catch {
      /* ignore */
    }
  }
  try {
    child.kill();
  } catch {
    /* ignore */
  }
}

function startBackend() {
  ensureDirs();
  rotateBackendLog();
  try {
    logStream = fs.createWriteStream(LOG_FILE, { flags: 'a', encoding: 'utf8' });
  } catch {
    logStream = null;
  }
  recentLogLines = [];
  backendExitedFlag = false;
  backendSpawnError = '';
  backendStopping = false;
  backendExitedUnexpected = false;

  backendReadyPromise = (async () => {
    const fail = (error) => ({
      ok: false,
      error,
      logPath: LOG_FILE,
      dataDir: DATA_DIR,
      isPackaged: app.isPackaged,
      appVersion: APP_VERSION,
    });

    try {
      prepareLiteModelDirs();
      if (!fs.existsSync(MODELS_DIR)) {
        return fail(`找不到本地语音模型目录：${MODELS_DIR}`);
      }
      if (!fs.existsSync(BREEZE_DIR)) {
        return fail(`找不到 Breeze TTS 2 本地运行时目录：${BREEZE_DIR}`);
      }
      const port = await findFreePort();
      const token = crypto.randomBytes(24).toString('hex');
      const baseUrl = `http://127.0.0.1:${port}`;
      const wsUrl = `ws://127.0.0.1:${port}/ws?token=${encodeURIComponent(token)}`;
      currentPort = port;
      currentToken = token;
      currentBaseUrl = baseUrl;

      const launch = resolveBackendLaunch();
      const backendArgs = [
        ...launch.prefixArgs,
        '--host',
        '127.0.0.1',
        '--port',
        String(port),
        '--token',
        token,
        '--data-dir',
        DATA_DIR,
        '--models-dir',
        MODELS_DIR,
        '--breeze-dir',
        BREEZE_DIR,
        ...(LITE_MODE ? ['--local-models-optional'] : []),
        '--parent-pid',
        String(process.pid),
      ];

      try {
        logStream?.write(`\n===== backend starting ${new Date().toISOString()} =====\n`);
      } catch {
        /* ignore */
      }

      const env = { ...process.env, PYTHONUTF8: '1', PYTHONIOENCODING: 'utf-8', PYTHONUNBUFFERED: '1' };
      // Do not leak E2E-only variables into the backend process environment.
      delete env.VOICECHAT_FAKE_AUDIO;
      delete env.VOICECHAT_PYTHON;
      delete env.VITE_DEV_SERVER_URL;

      const child = spawn(launch.command, backendArgs, {
        cwd: launch.cwd,
        env,
        windowsHide: true,
        stdio: ['ignore', 'pipe', 'pipe'],
      });
      backendChild = child;

      child.stdout?.on('data', pushLogChunk);
      child.stderr?.on('data', pushLogChunk);
      child.on('error', (err) => {
        backendSpawnError = err?.message || '进程启动失败';
        backendExitedFlag = true;
        try {
          logStream?.write(`[electron] backend spawn error: ${backendSpawnError}\n`);
        } catch {
          /* ignore */
        }
      });
      child.on('exit', (code, signal) => {
        backendExitedFlag = true;
        if (backendChild === child) backendChild = null;
        try {
          logStream?.write(`[electron] backend exited code=${code} signal=${signal}\n`);
        } catch {
          /* ignore */
        }
        if (!quitting && !backendStopping) {
          backendExitedUnexpected = true;
          if (mainWindow && !mainWindow.isDestroyed()) {
            try {
              mainWindow.webContents.send('backend:exit', code === null ? -1 : code);
            } catch {
              /* ignore */
            }
          }
        }
      });

      const deadline = Date.now() + 45000;
      let healthy = false;
      while (Date.now() < deadline) {
        if (backendExitedFlag) break;
        if (await checkHealth(port)) {
          healthy = true;
          break;
        }
        await sleep(140);
      }

      if (!healthy) {
        stopBackend();
        const reason = backendSpawnError || (backendExitedFlag ? '后端进程提前退出' : '启动超时');
        const tail = logTail();
        return fail(`本地语音服务启动失败（${reason}）。${tail ? `日志：${tail}` : ''}`);
      }

      backendInfo = {
        ok: true,
        baseUrl,
        wsUrl,
        token,
        logPath: LOG_FILE,
        dataDir: DATA_DIR,
        isPackaged: app.isPackaged,
        appVersion: APP_VERSION,
        liteMode: LITE_MODE,
      };
      return backendInfo;
    } catch (err) {
      stopBackend();
      return fail(`本地语音服务启动失败：${err?.message || String(err)}`);
    }
  })();

  return backendReadyPromise;
}

// ---------------------------------------------------------------------------
// Window creation
// ---------------------------------------------------------------------------
function resolveIconPath() {
  const candidates = [
    path.join(PROJECT_ROOT, 'build', 'icon.ico'),
    path.join(process.resourcesPath || '', 'icon.ico'),
  ];
  for (const candidate of candidates) {
    try {
      if (candidate && fs.existsSync(candidate)) return candidate;
    } catch {
      /* ignore */
    }
  }
  return undefined;
}

function createWindow() {
  const icon = resolveIconPath();
  mainWindow = new BrowserWindow({
    width: 1180,
    height: 820,
    minWidth: 940,
    minHeight: 640,
    show: false,
    frame: false,
    title: '语聊',
    backgroundColor: '#ffffff',
    icon,
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      spellcheck: false,
      webSecurity: true,
      allowRunningInsecureContent: false,
      backgroundThrottling: false,
    },
  });

  mainWindow.once('ready-to-show', () => {
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.show();
      mainWindow.focus();
    }
  });
  setTimeout(() => {
    if (mainWindow && !mainWindow.isDestroyed() && !mainWindow.isVisible()) mainWindow.show();
  }, 4000);

  const sendMaximized = () => {
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send('window:maximized', mainWindow.isMaximized());
    }
  };
  mainWindow.on('maximize', sendMaximized);
  mainWindow.on('unmaximize', sendMaximized);
  mainWindow.on('enter-full-screen', sendMaximized);
  mainWindow.on('leave-full-screen', sendMaximized);

  mainWindow.on('closed', () => {
    destroyMouseOverlay();
    mainWindow = null;
  });

  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//i.test(url)) void shell.openExternal(url);
    return { action: 'deny' };
  });

  mainWindow.webContents.on('will-navigate', (event, url) => {
    const current = mainWindow?.webContents.getURL() || '';
    if (url === current) return;
    if (IS_DEV && DEV_SERVER_URL && url.startsWith(DEV_SERVER_URL)) return;
    if (!IS_DEV && url.startsWith('file://')) return;
    event.preventDefault();
    if (/^https?:\/\//i.test(url)) void shell.openExternal(url);
  });

  if (IS_DEV && DEV_SERVER_URL) {
    void mainWindow.loadURL(DEV_SERVER_URL);
  } else {
    void mainWindow.loadFile(path.join(PROJECT_ROOT, 'dist-renderer', 'index.html'));
  }
}

// ---------------------------------------------------------------------------
// Multi-mouse desktop overlay (transparent, click-through, excluded from capture)
// ---------------------------------------------------------------------------
let mouseOverlayWindow = null;
let mouseOverlayReady = false;
let lastMouseOverlayState = null;

function overlayUnionBounds() {
  const displays = screen.getAllDisplays();
  if (!displays.length) return { x: 0, y: 0, width: 1, height: 1 };
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  for (const d of displays) {
    const b = d.bounds;
    minX = Math.min(minX, b.x);
    minY = Math.min(minY, b.y);
    maxX = Math.max(maxX, b.x + b.width);
    maxY = Math.max(maxY, b.y + b.height);
  }
  return { x: Math.round(minX), y: Math.round(minY), width: Math.max(1, Math.round(maxX - minX)), height: Math.max(1, Math.round(maxY - minY)) };
}

function destroyMouseOverlay() {
  lastMouseOverlayState = null;
  mouseOverlayReady = false;
  if (mouseOverlayWindow && !mouseOverlayWindow.isDestroyed()) {
    try {
      mouseOverlayWindow.destroy();
    } catch {
      /* ignore */
    }
  }
  mouseOverlayWindow = null;
}

function hideMouseOverlay() {
  lastMouseOverlayState = null;
  if (mouseOverlayWindow && !mouseOverlayWindow.isDestroyed()) {
    try {
      mouseOverlayWindow.webContents.send('overlay:state', { mice: [] });
    } catch {
      /* ignore */
    }
    try {
      mouseOverlayWindow.hide();
    } catch {
      /* ignore */
    }
  }
}

function ensureMouseOverlay() {
  if (mouseOverlayWindow && !mouseOverlayWindow.isDestroyed()) return mouseOverlayWindow;
  const bounds = overlayUnionBounds();
  const win = new BrowserWindow({
    x: bounds.x,
    y: bounds.y,
    width: bounds.width,
    height: bounds.height,
    frame: false,
    transparent: true,
    backgroundColor: '#00000000',
    hasShadow: false,
    show: false,
    focusable: false,
    resizable: false,
    movable: false,
    minimizable: false,
    maximizable: false,
    fullscreenable: false,
    skipTaskbar: true,
    acceptFirstMouse: false,
    enableLargerThanScreen: true,
    webPreferences: {
      preload: path.join(__dirname, 'mouse-overlay-preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      backgroundThrottling: false,
    },
  });
  mouseOverlayReady = false;
  win.setIgnoreMouseEvents(true);
  win.setAlwaysOnTop(true, 'screen-saver');
  try {
    win.setFocusable(false);
  } catch {
    /* ignore */
  }
  try {
    win.setContentProtection(true);
  } catch {
    /* ignore */
  }
  win.webContents.on('did-finish-load', () => {
    mouseOverlayReady = true;
    if (lastMouseOverlayState && mouseOverlayWindow && !mouseOverlayWindow.isDestroyed()) {
      mouseOverlayWindow.webContents.send('overlay:state', lastMouseOverlayState);
    }
  });
  win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  win.webContents.on('will-navigate', (event) => event.preventDefault());
  win.on('closed', () => {
    if (mouseOverlayWindow === win) {
      mouseOverlayWindow = null;
      mouseOverlayReady = false;
    }
  });
  mouseOverlayWindow = win;
  void win.loadFile(path.join(__dirname, 'mouse-overlay.html'));
  return win;
}

function updateMouseOverlay(payload) {
  if (!payload || !payload.visible || !Array.isArray(payload.mice) || payload.mice.length === 0) {
    hideMouseOverlay();
    return false;
  }
  const union = overlayUnionBounds();
  const win = ensureMouseOverlay();
  try {
    win.setBounds(union);
  } catch {
    /* ignore */
  }
  const shotW = Math.max(1, Number(payload.shotWidth) || 1);
  const shotH = Math.max(1, Number(payload.shotHeight) || 1);
  const dispLeft = Number(payload.displayLeft) || 0;
  const dispTop = Number(payload.displayTop) || 0;
  const dispW = Math.max(1, Number(payload.displayWidth) || shotW);
  const dispH = Math.max(1, Number(payload.displayHeight) || shotH);
  const mice = [];
  for (const raw of payload.mice.slice(0, 39)) {
    if (!raw || raw.role === 'main') continue;
    const px = dispLeft + (Number(raw.x) / shotW) * dispW;
    const py = dispTop + (Number(raw.y) / shotH) * dispH;
    if (!Number.isFinite(px) || !Number.isFinite(py)) continue;
    let dip = { x: px, y: py };
    try {
      if (typeof screen.screenToDipPoint === 'function') {
        dip = screen.screenToDipPoint({ x: Math.round(px), y: Math.round(py) });
      }
    } catch {
      /* ignore */
    }
    mice.push({
      id: String(raw.id || 'sub'),
      label: String(raw.label || '子鼠标'),
      color: /^#[0-9a-fA-F]{3,8}$/.test(String(raw.color || '')) ? raw.color : '#2563eb',
      x: Math.round((dip.x - union.x) * 10) / 10,
      y: Math.round((dip.y - union.y) * 10) / 10,
      busy: !!raw.busy,
      pressed: Array.isArray(raw.pressed) ? raw.pressed.slice(0, 3).map(String) : [],
    });
  }
  if (!mice.length) {
    hideMouseOverlay();
    return false;
  }
  lastMouseOverlayState = { mice };
  if (mouseOverlayReady && !win.isDestroyed()) {
    try {
      win.webContents.send('overlay:state', lastMouseOverlayState);
    } catch {
      /* ignore */
    }
  }
  try {
    if (!win.isVisible()) win.showInactive();
    win.setAlwaysOnTop(true, 'screen-saver');
  } catch {
    /* ignore */
  }
  return true;
}

// ---------------------------------------------------------------------------
// IPC
// ---------------------------------------------------------------------------
function registerIpc() {
  ipcMain.handle('backend:info', async () => {
    const info = await backendReadyPromise;
    if (info && info.ok && backendExitedUnexpected) {
      return { ...info, ok: false, error: '本地语音服务已意外退出，请重新启动应用。' };
    }
    return info;
  });

  ipcMain.handle('window:minimize', () => {
    mainWindow?.minimize();
  });

  ipcMain.handle('window:toggle-maximize', () => {
    if (!mainWindow) return false;
    if (mainWindow.isMaximized()) mainWindow.unmaximize();
    else mainWindow.maximize();
    return mainWindow.isMaximized();
  });

  ipcMain.handle('window:close', () => {
    mainWindow?.close();
  });

  ipcMain.handle('window:is-maximized', () => !!mainWindow?.isMaximized());

  ipcMain.handle('mouse-overlay:update', (_event, payload) => updateMouseOverlay(payload));

ipcMain.handle('dialog:choose-folder', async (_event, defaultPath) => {
  try {
    const result = await dialog.showOpenDialog(mainWindow || undefined, {
      title: '选择文件夹',
      defaultPath: typeof defaultPath === 'string' && defaultPath.trim() ? defaultPath.trim() : undefined,
      properties: ['openDirectory', 'createDirectory'],
    });
    if (result.canceled || !result.filePaths || !result.filePaths.length) return '';
    return result.filePaths[0] || '';
  } catch {
    return '';
  }
});

  ipcMain.handle('shell:open-external', async (_event, url) => {
    if (typeof url === 'string' && /^https?:\/\//i.test(url)) {
      await shell.openExternal(url);
    }
  });

  ipcMain.handle('shell:open-data-dir', async () => {
    try {
      fs.mkdirSync(DATA_DIR, { recursive: true });
    } catch {
      /* ignore */
    }
    const err = await shell.openPath(DATA_DIR);
    if (err) console.error('openDataDir failed:', err);
  });

  ipcMain.handle('shell:open-log', async () => {
    try {
      fs.mkdirSync(LOGS_DIR, { recursive: true });
      if (!fs.existsSync(LOG_FILE)) fs.writeFileSync(LOG_FILE, '', 'utf8');
    } catch {
      /* ignore */
    }
    const err = await shell.openPath(LOG_FILE);
    if (err) console.error('openLog failed:', err);
  });

  ipcMain.handle('shell:open-sound-settings', async () => {
    try {
      await shell.openExternal('ms-settings:sound');
    } catch (err) {
      console.error('openSoundSettings failed:', err);
    }
  });

  ipcMain.on('theme:set', (_event, theme) => {
    const dark = theme === 'dark';
    try {
      nativeTheme.themeSource = dark ? 'dark' : 'light';
    } catch {
      /* ignore */
    }
    try {
      mainWindow?.setBackgroundColor(dark ? '#212121' : '#ffffff');
    } catch {
      /* ignore */
    }
  });

  ipcMain.handle('app:quit', () => {
    quitting = true;
    stopBackend();
    app.quit();
  });

  ipcMain.handle('app:relaunch', () => {
    quitting = true;
    stopBackend();
    app.relaunch();
    app.exit(0);
  });
}

function configurePermissions() {
  try {
    const ses = session.defaultSession;
    const allowed = new Set(['media', 'clipboard-sanitized-write']);
    ses.setPermissionRequestHandler((_wc, permission, callback) => {
      callback(allowed.has(permission));
    });
    ses.setPermissionCheckHandler((_wc, permission) => allowed.has(permission));
  } catch (err) {
    console.error('configurePermissions failed:', err);
  }
}

// ---------------------------------------------------------------------------
// App lifecycle
// ---------------------------------------------------------------------------
if (gotSingleInstanceLock) {
  app.on('second-instance', () => {
    if (mainWindow) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.show();
      mainWindow.focus();
    }
  });

  app.whenReady().then(() => {
    Menu.setApplicationMenu(null);
    ensureDirs();
    registerIpc();
    configurePermissions();
    startBackend();
    createWindow();

    // Emergency stop even while another window is focused during computer mode.
    try {
      globalShortcut.register('Control+Alt+Escape', () => {
        if (mainWindow && !mainWindow.isDestroyed()) {
          mainWindow.webContents.send('computer:abort-shortcut');
        }
      });
    } catch (err) {
      console.error('register global abort shortcut failed:', err);
    }

    app.on('activate', () => {
      if (BrowserWindow.getAllWindows().length === 0) createWindow();
    });
  });

  app.on('window-all-closed', () => {
    app.quit();
  });

  app.on('before-quit', () => {
    quitting = true;
    destroyMouseOverlay();
    stopBackend();
  });

  app.on('will-quit', () => {
    backendStopping = true;
    try {
      globalShortcut.unregisterAll();
    } catch {
      /* ignore */
    }
    try {
      logStream?.end();
    } catch {
      /* ignore */
    }
  });
}