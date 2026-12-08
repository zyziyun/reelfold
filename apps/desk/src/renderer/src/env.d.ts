import type { DeskApi } from '../../shared/deskApi';

declare global {
  /** apps/desk/package.json version (vite define) */
  const __APP_VERSION__: string;
  /** Vite's import.meta.glob (used by lib/art.ts for the bundled background art) */
  interface ImportMeta {
    glob<T = unknown>(pattern: string, options?: { eager?: boolean; query?: string; import?: string }): Record<string, T>;
  }
  interface Window {
    desk: DeskApi;
  }
}
export {};
