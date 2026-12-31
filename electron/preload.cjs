'use strict';

const { contextBridge, ipcRenderer } = require('electron');

function subscribe(channel, callback) {
  if (typeof callback !== 'function') return () => {};
  const listener = (_event, payload) => callback(payload);
  ipcRenderer.on(channel, listener);
  return () => {
    try {
      ipcRenderer.removeListener(channel, listener);
    } catch {
      /* ignore */
    }
  };
}

contextBridge.exposeInMainWorld('voiceChat', {
  getBackendInfo: () => ipcRenderer.invoke('backend:info'),
  minimize: () => ipcRenderer.invoke('window:minimize'),
  toggleMaximize: () => ipcRenderer.invoke('window:toggle-maximize'),
  close: () => ipcRenderer.invoke('window:close'),
  isMaximized: () => ipcRenderer.invoke('window:is-maximized'),
  onMaximizedChange: (cb) => subscribe('window:maximized', cb),
  onBackendExit: (cb) => subscribe('backend:exit', cb),
  onAbortShortcut: (cb) => subscribe('computer:abort-shortcut', cb),
  updateMouseOverlay: (payload) => ipcRenderer.invoke('mouse-overlay:update', payload),
  chooseFolder: (defaultPath) => ipcRenderer.invoke('dialog:choose-folder', defaultPath),
  openExternal: (url) => ipcRenderer.invoke('shell:open-external', url),
  openDataDir: () => ipcRenderer.invoke('shell:open-data-dir'),
  openLog: () => ipcRenderer.invoke('shell:open-log'),
  openSoundSettings: () => ipcRenderer.invoke('shell:open-sound-settings'),
  setTheme: (theme) => ipcRenderer.send('theme:set', theme),
  quitApp: () => ipcRenderer.invoke('app:quit'),
  relaunchApp: () => ipcRenderer.invoke('app:relaunch'),
  platform: process.platform,
});