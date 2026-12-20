import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// Use relative base './' so GitHub Pages subpath (https://<user>.github.io/<repo>/)
// and local preview both resolve assets, manifest, SW, and JSON data identically.
export default defineConfig({
  base: './',
  plugins: [react()],
  build: {
    outDir: 'dist',
    assetsDir: 'assets',
    sourcemap: false,
  },
});
