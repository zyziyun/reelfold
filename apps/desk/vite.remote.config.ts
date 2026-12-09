import react from '@vitejs/plugin-react';
import { resolve } from 'node:path';
import { defineConfig, type Plugin } from 'vite';
import { tokens } from './src/renderer/src/theme/tokens';

// The phone web app (src/remote) -> out/remote, deployed with the relay Worker (apps/relay, remote.reelfold.com).
// Its manifest colours come from the same Radix tokens as the desk (light theme, teal accent).
const tk = tokens('notebook-light', 'teal');
const manifest: Plugin = {
  name: 'reelfold-remote-manifest',
  generateBundle() {
    this.emitFile({
      type: 'asset',
      fileName: 'manifest.webmanifest',
      source: JSON.stringify({
        name: 'Reelfold',
        short_name: 'Reelfold',
        description: 'Watch and control Reelfold on your computer from your phone.',
        start_url: '/',
        scope: '/',
        display: 'standalone',
        background_color: tk.bg,
        theme_color: tk.bg,
        icons: [
          { src: '/icon-192.png', sizes: '192x192', type: 'image/png' },
          { src: '/icon-512.png', sizes: '512x512', type: 'image/png' },
        ],
      }),
    });
  },
};

export default defineConfig({
  root: resolve(import.meta.dirname, 'src/remote'),
  base: '/',
  publicDir: resolve(import.meta.dirname, 'src/remote/public'),
  plugins: [react(), manifest],
  define: { __APP_VERSION__: JSON.stringify('remote'), __REELFOLD_EDITION__: JSON.stringify('full') },
  server: { port: 5199, strictPort: true, host: '0.0.0.0' },
  build: {
    outDir: resolve(import.meta.dirname, 'out/remote'),
    emptyOutDir: true,
    target: ['safari16', 'chrome110'],
    sourcemap: false,
  },
});
