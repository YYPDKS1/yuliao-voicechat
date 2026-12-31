import type { AppearancePalette, AppearanceSettings, BackendConfig, GlassMode, Theme, UiStyle } from '../types';

export const DEFAULT_APPEARANCE: AppearanceSettings = {
  appearance_bg_image: '',
  appearance_bg_blur: 10,
  appearance_bg_dim: 20,
  appearance_glass_mode: 'off',
  appearance_glass_strength: 60,
  appearance_accent: '',
  appearance_palette: 'mono',
  appearance_tone: '#5b8def',
  appearance_ui_style: 'minimal',
};

export interface PalettePreset {
  id: AppearancePalette;
  name: string;
  desc: string;
  tone: string;
}

/** Overall colour tone presets. `mono` keeps the original black & white look. */
export const PALETTE_PRESETS: PalettePreset[] = [
  { id: 'mono', name: '经典黑白', desc: '纯净极简，原版质感', tone: '#64748b' },
  { id: 'warm', name: '奶油暖阳', desc: '温暖柔和的米杏色', tone: '#d99a5b' },
  { id: 'cool', name: '清冷雾蓝', desc: '冷静克制的雾蓝色', tone: '#5b8def' },
  { id: 'forest', name: '森系青绿', desc: '自然沉静的松石绿', tone: '#3f9c78' },
  { id: 'sakura', name: '樱粉柔光', desc: '轻盈柔软的樱花粉', tone: '#e4869f' },
  { id: 'violet', name: '紫罗兰梦', desc: '优雅神秘的暮紫色', tone: '#8b6fe8' },
  { id: 'custom', name: '自定义', desc: '任选你的专属主色', tone: '#5b8def' },
];

export interface AccentPreset {
  id: string;
  name: string;
  color: string;
}

/** Accent presets. Empty colour = original monochrome accent. */
export const ACCENT_PRESETS: AccentPreset[] = [
  { id: 'mono', name: '经典黑白', color: '' },
  { id: 'indigo', name: '靛蓝', color: '#4f6ef7' },
  { id: 'violet', name: '紫罗兰', color: '#8b5cf6' },
  { id: 'teal', name: '青碧', color: '#0d9488' },
  { id: 'emerald', name: '翡翠', color: '#159a6b' },
  { id: 'coral', name: '珊瑚', color: '#e85d4a' },
  { id: 'rose', name: '樱粉', color: '#e2558a' },
  { id: 'amber', name: '琥珀', color: '#d98b12' },
];

export interface UiStylePreset {
  id: UiStyle;
  name: string;
  desc: string;
}

export const UI_STYLE_PRESETS: UiStylePreset[] = [
  { id: 'minimal', name: '极简', desc: '克制留白，经典黑白' },
  { id: 'soft', name: '圆润', desc: '大圆角与柔和浮起' },
  { id: 'sharp', name: '硬朗', desc: '利落直角与清晰边框' },
  { id: 'editorial', name: '纸感', desc: '衬线排版，杂志书卷气' },
  { id: 'neon', name: '霓虹', desc: '强调色光晕与科技感' },
];

export interface GlassPreset {
  id: GlassMode;
  name: string;
  desc: string;
}

export const GLASS_PRESETS: GlassPreset[] = [
  { id: 'off', name: '默认质感', desc: '干净实色面板，清晰利落' },
  { id: 'frosted', name: '毛玻璃', desc: '柔焦透视，模糊背后的画面' },
  { id: 'liquid', name: '液态玻璃', desc: '流动高光、折射边缘与通透景深' },
];

const HEX_RE = /^#[0-9a-fA-F]{6}$/;

export function isHexColor(value: unknown): value is string {
  return typeof value === 'string' && HEX_RE.test(value.trim());
}

export function paletteTone(palette: AppearancePalette, customTone: string): string {
  const preset = PALETTE_PRESETS.find((p) => p.id === palette);
  if (!preset) return '#64748b';
  if (palette === 'custom') return isHexColor(customTone) ? customTone.trim().toLowerCase() : '#5b8def';
  return preset.tone;
}

export function appearanceFromConfig(config: BackendConfig | null | undefined): AppearanceSettings {
  if (!config) return { ...DEFAULT_APPEARANCE };
  return {
    appearance_bg_image: typeof config.appearance_bg_image === 'string' ? config.appearance_bg_image : '',
    appearance_bg_blur: Number.isFinite(Number(config.appearance_bg_blur)) ? Number(config.appearance_bg_blur) : DEFAULT_APPEARANCE.appearance_bg_blur,
    appearance_bg_dim: Number.isFinite(Number(config.appearance_bg_dim)) ? Number(config.appearance_bg_dim) : DEFAULT_APPEARANCE.appearance_bg_dim,
    appearance_glass_mode: (['off', 'frosted', 'liquid'] as GlassMode[]).includes(config.appearance_glass_mode as GlassMode)
      ? (config.appearance_glass_mode as GlassMode)
      : 'off',
    appearance_glass_strength: Number.isFinite(Number(config.appearance_glass_strength))
      ? Number(config.appearance_glass_strength)
      : DEFAULT_APPEARANCE.appearance_glass_strength,
    appearance_accent: isHexColor(config.appearance_accent) ? config.appearance_accent.toLowerCase() : '',
    appearance_palette: PALETTE_PRESETS.some((p) => p.id === config.appearance_palette)
      ? (config.appearance_palette as AppearancePalette)
      : 'mono',
    appearance_tone: isHexColor(config.appearance_tone) ? config.appearance_tone.toLowerCase() : DEFAULT_APPEARANCE.appearance_tone,
    appearance_ui_style: UI_STYLE_PRESETS.some((s) => s.id === config.appearance_ui_style)
      ? (config.appearance_ui_style as UiStyle)
      : 'minimal',
  };
}

function hexLuminance(hex: string): number {
  const m = /^#([0-9a-f]{6})$/i.exec(hex);
  if (!m) return 0;
  const n = parseInt(m[1], 16);
  const r = ((n >> 16) & 255) / 255;
  const g = ((n >> 8) & 255) / 255;
  const b = (n & 255) / 255;
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

const clampNum = (value: number, low: number, high: number): number => Math.max(low, Math.min(high, value));

/**
 * Apply the appearance draft to the document root as data attributes + CSS
 * custom properties. Calling it repeatedly is cheap (settings live preview).
 */
export function applyAppearance(root: HTMLElement, settings: Partial<AppearanceSettings> | null | undefined, theme: Theme): void {
  const a: AppearanceSettings = { ...DEFAULT_APPEARANCE, ...(settings || {}) };
  const hasImage = typeof a.appearance_bg_image === 'string' && a.appearance_bg_image.startsWith('data:image/');
  root.dataset.bgImage = hasImage ? 'on' : 'off';
  if (hasImage) root.style.setProperty('--bg-image', `url("${a.appearance_bg_image}")`);
  else root.style.removeProperty('--bg-image');

  const blur = clampNum(Number(a.appearance_bg_blur) || 0, 0, 40);
  const dim = clampNum(Number(a.appearance_bg_dim) || 0, 0, 80);
  const strength = clampNum(Number(a.appearance_glass_strength) || 0, 0, 100);
  root.style.setProperty('--bg-blur', `${blur.toFixed(1)}px`);
  root.style.setProperty('--bg-dim-alpha', (dim / 100).toFixed(2));
  root.style.setProperty('--glass-blur', `${(6 + strength * 0.26).toFixed(1)}px`);
  root.style.setProperty('--glass-blur-strong', `${(9 + strength * 0.34).toFixed(1)}px`);
  root.style.setProperty('--glass-sat', `${Math.round(116 + strength * 0.86)}%`);
  root.style.setProperty('--glass-strength-num', (strength / 100).toFixed(2));

  root.dataset.glass = a.appearance_glass_mode || 'off';
  root.dataset.palette = a.appearance_palette || 'mono';
  root.dataset.uiStyle = a.appearance_ui_style || 'minimal';
  root.style.setProperty('--tone', paletteTone(a.appearance_palette, a.appearance_tone));

  if (isHexColor(a.appearance_accent)) {
    const accent = a.appearance_accent.toLowerCase();
    root.dataset.accent = 'on';
    root.style.setProperty('--accent', accent);
    root.style.setProperty('--accent-hover', `color-mix(in srgb, ${accent} 84%, ${theme === 'dark' ? '#ffffff' : '#000000'})`);
    root.style.setProperty('--accent-text', hexLuminance(accent) > 0.62 ? '#111214' : '#ffffff');
    root.style.setProperty('--accent-soft', `color-mix(in srgb, ${accent} 14%, transparent)`);
    root.style.setProperty('--accent-ring', `color-mix(in srgb, ${accent} 34%, transparent)`);
    root.style.setProperty('--accent-glow', `color-mix(in srgb, ${accent} 48%, transparent)`);
  } else {
    root.dataset.accent = 'off';
    for (const key of ['--accent', '--accent-hover', '--accent-text', '--accent-soft', '--accent-ring', '--accent-glow']) {
      root.style.removeProperty(key);
    }
  }
}

function fileToDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ''));
    reader.onerror = () => reject(new Error('读取图片失败，请重试。'));
    reader.readAsDataURL(file);
  });
}

/**
 * Read a user-picked background image, downscale it to at most 1920px on the
 * long side and encode it as a compact data URL that fits the backend's
 * ~3MB config budget. Small opaque/simple images keep the original file.
 */
export async function imageFileToAppearanceDataUrl(file: File): Promise<string> {
  if (!/^image\/(png|jpeg|jpg|webp)$/i.test(file.type)) {
    throw new Error('仅支持 JPG、PNG、WebP 格式的图片。');
  }
  if (file.size > 20 * 1024 * 1024) {
    throw new Error('图片过大，请选择 20MB 以内的图片。');
  }
  let bitmap: ImageBitmap;
  try {
    bitmap = await createImageBitmap(file);
  } catch {
    throw new Error('无法解析这张图片，请更换图片后重试。');
  }
  try {
    const maxSideCap = 1920;
    let maxSide = maxSideCap;
    // Keep small PNGs (with possible transparency) untouched if they fit.
    if (file.type === 'image/png' && file.size <= 2_200_000 && Math.max(bitmap.width, bitmap.height) <= maxSideCap) {
      const original = await fileToDataUrl(file);
      if (original.length <= 3_600_000) return original;
    }
    let quality = 0.86;
    for (let attempt = 0; attempt < 7; attempt += 1) {
      const scale = Math.min(1, maxSide / Math.max(bitmap.width, bitmap.height));
      const w = Math.max(1, Math.round(bitmap.width * scale));
      const h = Math.max(1, Math.round(bitmap.height * scale));
      const canvas = document.createElement('canvas');
      canvas.width = w;
      canvas.height = h;
      const ctx = canvas.getContext('2d');
      if (!ctx) throw new Error('当前环境无法处理图片。');
      ctx.fillStyle = '#101216';
      ctx.fillRect(0, 0, w, h);
      ctx.drawImage(bitmap, 0, 0, w, h);
      const dataUrl = canvas.toDataURL('image/jpeg', quality);
      if (dataUrl.length <= 3_600_000 && dataUrl.length <= 4_000_000) return dataUrl;
      if (quality > 0.62) {
        quality = Math.max(0.6, quality - 0.12);
      } else {
        maxSide = Math.round(maxSide * 0.82);
        quality = 0.74;
      }
      if (maxSide < 640) break;
    }
    throw new Error('图片压缩后仍然过大，请更换尺寸更小的图片。');
  } finally {
    try {
      bitmap.close();
    } catch {
      /* ignore */
    }
  }
}
