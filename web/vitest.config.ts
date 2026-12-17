import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  test: {
    environment: 'jsdom',
    // Full-screen axe scans take seconds each under full worker parallelism (the pre-push hook);
    // the 5 s default made them flaky. ponytail: raise per test instead if one test gets slow alone.
    testTimeout: 20_000,
    // Each worker runs its own jsdom; one per core exhausted memory on the dev machine ("Failed to
    // start forks worker"). Four keeps the suite stable at a similar wall time.
    maxWorkers: 4,
    include: ['src/**/*.test.{ts,tsx}', 'src/**/*.Tests.{ts,tsx}', 'tests/ip/**/*.test.ts'],
  },
});
