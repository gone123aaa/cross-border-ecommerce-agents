import { resolve } from 'path'
import { defineConfig, loadEnv } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const backendTarget = env.VITE_BACKEND_TARGET || 'http://localhost:8000'

  return {
    plugins: [vue()],
    resolve: {
      alias: {
        '@': resolve(__dirname, 'src')
      }
    },
    css: {
      preprocessorOptions: {
        scss: {
          api: 'modern-compiler',
          silenceDeprecations: ['import', 'global-builtin', 'color-functions']
        }
      }
    },
    server: {
      port: 5173,
      open: false,
      proxy: {
        '/api': {
          target: backendTarget,
          changeOrigin: true,
          timeout: 180000,
          proxyTimeout: 180000
        }
      }
    },
    build: {
      outDir: 'dist',
      assetsDir: 'static'
    }
  }
})
