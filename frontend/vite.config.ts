import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  build: {
    // maplibre-gl 的 worker 文件在 node_modules 里，Vite 不会自动把它复制到 dist
    // 需要用 vite-plugin-static-copy 或手动配置
    rollupOptions: {
      output: {
        // 手动分割，让 maplibre-gl 独立成 chunk
        manualChunks: {
          'maplibre-gl': ['maplibre-gl'],
        },
      },
    },
  },
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8090',
        changeOrigin: true,
      },
    },
  },
})
