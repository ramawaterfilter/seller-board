import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  test: {
    environment: 'jsdom',
    // Full-screen axe scans take seconds each under full worker parallelism (the pre-push hook);
    // the 5 s default made them flaky. ponytail: raise per test instead if one test gets slow alone.
    testTimeout: 20_000,
    include: ['src/**/*.test.{ts,tsx}', 'src/**/*.Tests.{ts,tsx}', 'tests/ip/**/*.test.ts'],
  },
});
