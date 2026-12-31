import { flushSync } from 'react-dom';

/**
 * Lightweight wrapper around the browser View Transitions API.
 *
 * The whole UI is designed around a calm black/white look, so instead of
 * animated widgets flying around we use a few restrained "pan + zoom" scene
 * transitions: conversation switching, opening / closing settings and theme
 * changes. Each transition is labelled through `data-vt` on <html>; CSS uses
 * that label to give only the relevant element a `view-transition-name` and
 * choreograph the old / new snapshots.
 */
export type MotionKind = 'chat-next' | 'chat-prev' | 'chat-zoom' | 'settings-open' | 'settings-close' | 'theme';

interface ViewTransitionHandle {
  finished: Promise<void>;
  ready: Promise<void>;
  updateCallbackDone: Promise<void>;
  skipTransition(): void;
}

type DocumentWithViewTransitions = Document & {
  startViewTransition?: (callback: () => void | Promise<void>) => ViewTransitionHandle;
};

let activeTransition: ViewTransitionHandle | null = null;
let safetyTimer: number | null = null;

function prefersReducedMotion(): boolean {
  try {
    return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  } catch {
    return false;
  }
}

export function motionAvailable(): boolean {
  return typeof document !== 'undefined' && typeof (document as DocumentWithViewTransitions).startViewTransition === 'function';
}

/**
 * Run a React state update inside a view transition. Falls back to a plain
 * synchronous update when the API is unavailable or the user prefers reduced
 * motion, so behaviour never depends on the animation being supported.
 */
export function startMotion(kind: MotionKind, update: () => void): void {
  const doc = document as DocumentWithViewTransitions;
  if (!motionAvailable() || prefersReducedMotion()) {
    update();
    return;
  }

  if (activeTransition) {
    try {
      activeTransition.skipTransition();
    } catch {
      /* an already finishing transition is fine */
    }
    activeTransition = null;
  }

  const root = document.documentElement;
  root.dataset.vt = kind;

  let vt: ViewTransitionHandle;
  try {
    vt = doc.startViewTransition!(() => {
      flushSync(() => {
        update();
      });
    });
  } catch {
    delete root.dataset.vt;
    update();
    return;
  }

  activeTransition = vt;
  const finish = () => {
    if (activeTransition === vt) {
      activeTransition = null;
      if (root.dataset.vt === kind) delete root.dataset.vt;
    }
  };
  vt.finished.catch(() => {}).finally(finish);
  vt.updateCallbackDone.catch(() => {});

  if (safetyTimer !== null) window.clearTimeout(safetyTimer);
  safetyTimer = window.setTimeout(() => {
    if (activeTransition === vt) {
      try {
        vt.skipTransition();
      } catch {
        /* ignore */
      }
      finish();
    }
  }, 1400);
}
