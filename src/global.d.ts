import type { BackendInfo } from './types';

export interface VoiceChatBridge {
  getBackendInfo: () => Promise<BackendInfo>;
  minimize: () => Promise<void>;
  toggleMaximize: () => Promise<boolean>;
  close: () => Promise<void>;
  isMaximized: () => Promise<boolean>;
  onMaximizedChange: (cb: (maximized: boolean) => void) => () => void;
  onBackendExit: (cb: (code: number | null) => void) => () => void;
  onAbortShortcut: (cb: () => void) => () => void;
  openExternal: (url: string) => Promise<void>;
  openDataDir: () => Promise<void>;
  openLog: () => Promise<void>;
  openSoundSettings: () => Promise<void>;
  setTheme: (theme: 'light' | 'dark') => void;
  quitApp: () => Promise<void>;
  relaunchApp: () => Promise<void>;
  platform: string;
}

declare global {
  interface Window {
    voiceChat?: VoiceChatBridge;
  }
}

export {};