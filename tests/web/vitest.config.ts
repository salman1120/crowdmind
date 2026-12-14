import { createRequire } from "node:module";
import { dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

const require = createRequire(import.meta.url);
const webRequire = createRequire(new URL("../../src/web/package.json", import.meta.url));

export default defineConfig({
  root: fileURLToPath(new URL("../..", import.meta.url)),
  // Load Testing Library as ESM so Vite can resolve its React imports to the app’s React.
  resolve: {
    alias: {
      "@testing-library/react": require.resolve("@testing-library/react/dist/@testing-library/react.esm.js"),
      react: dirname(webRequire.resolve("react/package.json")),
      "react-dom": dirname(webRequire.resolve("react-dom/package.json")),
      "next/script": webRequire.resolve("next/script"),
    },
  },
  oxc: { jsx: { runtime: "automatic" } },
  test: {
    environment: "jsdom",
    include: ["tests/web/*.test.{ts,tsx}"],
    setupFiles: ["./tests/web/setup.ts"],
    server: { deps: { inline: ["@testing-library/react"] } },
    env: {
      NEXT_PUBLIC_API_URL: "http://localhost:8000",
      NEXT_PUBLIC_SUPABASE_URL: "",
      NEXT_PUBLIC_SUPABASE_ANON_KEY: "",
      NEXT_PUBLIC_TURNSTILE_SITE_KEY: "test-site-key",
    },
    coverage: {
      provider: "v8",
      include: ["src/web/{app,components,hooks,lib}/**/*.{ts,tsx}"],
      reporter: ["text", "json-summary"],
    },
  },
});
