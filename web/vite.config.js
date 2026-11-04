import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    // Live mode only: the dev server forwards /api to the local Python backend.
    // A production build (the Vercel site) has no proxy and never calls /api.
    proxy: { '/api': 'http://127.0.0.1:8000' },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    // Two runs: every test in mock mode (the default), and the *.live.test.jsx
    // files with VITE_BACKEND_MODE=live, the same switch the dev server uses.
    projects: [
      {
        extends: true,
        test: {
          name: 'mock',
          include: ['src/**/*.test.{js,jsx}'],
          exclude: ['src/**/*.live.test.{js,jsx}'],
        },
      },
      {
        extends: true,
        test: {
          name: 'live',
          include: ['src/**/*.live.test.{js,jsx}'],
          env: { VITE_BACKEND_MODE: 'live' },
        },
      },
    ],
  },
});
