import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Changes with every deploy; the running app compares it with /version.json to offer the update.
const env = (globalThis as { process?: { env: Record<string, string | undefined> } }).process?.env ?? {};
const BUILD_ID = env.GITHUB_SHA ?? "dev";

export default defineConfig({
  plugins: [
    react(),
    {
      name: "version-file",
      generateBundle(this: { emitFile: (file: { type: "asset"; fileName: string; source: string }) => void }) {
        this.emitFile({ type: "asset", fileName: "version.json", source: JSON.stringify({ build: BUILD_ID }) });
      },
    },
  ],
  define: { __BUILD_ID__: JSON.stringify(BUILD_ID) },
  server: { port: 5199, strictPort: true },
  build: { outDir: "dist", sourcemap: false },
  test: { environment: "node" },
} as never);
