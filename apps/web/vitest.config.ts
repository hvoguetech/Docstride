import { defineConfig } from 'vitest/config';
import { fileURLToPath } from 'node:url';
export default defineConfig({
  oxc: { jsx: { runtime: 'automatic' } },
  // Vite 7 transforms with esbuild (the `oxc` key above is for Vite 8+); without this, .tsx tests
  // compile JSX to React.createElement and fail with "React is not defined".
  esbuild: { jsx: 'automatic' },
  resolve: { alias: { '@': fileURLToPath(new URL('.', import.meta.url)) } },
});
