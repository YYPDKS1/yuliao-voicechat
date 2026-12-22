'use strict';

const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('mouseOverlay', {
  onState: (callback) => {
    if (typeof callback !== 'function') return;
    ipcRenderer.on('overlay:state', (_event, state) => callback(state));
  },
});