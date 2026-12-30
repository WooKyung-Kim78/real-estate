import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

// 로컬 전용 앱: Vite(5273) → 로컬 API 서버(127.0.0.1:8787) 프록시
export default defineConfig({
  plugins: [react(), tailwindcss()],
  root: 'src/app',
  publicDir: '../../public',
  build: { outDir: '../../dist/app', emptyOutDir: true },
  server: {
    host: '127.0.0.1',
    port: 5273,
    strictPort: true,
    proxy: {
      '^/api/': `http://127.0.0.1:${process.env.API_PORT ?? 8787}`,
    },
  },
});
