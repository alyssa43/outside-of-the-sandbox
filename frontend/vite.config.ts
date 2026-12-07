import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// Use Vite's --base option when deploying under a path.
export default defineConfig({
  plugins: [react()],
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    coverage: {
      // Every source file, not only the ones a test happens to import.
      include: ['src/**/*.{ts,tsx}'],
      exclude: ['src/**/*.test.{ts,tsx}', 'src/test/**', 'src/**/*.d.ts'],
    },
  },
})
