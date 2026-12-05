import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  // Transpile syntax for older Android System WebView versions used on some Sony devices.
  build: { target: 'es2015' },
  server: { host: '0.0.0.0' },
  preview: {
    host: '0.0.0.0',
    allowedHosts: ['alaska-gifts-frontend-production.up.railway.app'],
  },
});
