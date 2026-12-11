import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  server: { port: 3000 },
  preview: { port: 3000 },
  test: { environment: "happy-dom", include: ["src/**/*.dom.test.tsx"] }, // component tests only; src/lib/*.test.ts run under node --test
});
