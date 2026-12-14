import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // `npm run dev` talks to an API started on the host; in Docker, nginx does this.
  server: { port: 5174, proxy: { "/api": process.env.API_URL ?? "http://127.0.0.1:8000" } },
  // Inlined assets would need data: URLs, which the content security policy blocks.
  build: { assetsInlineLimit: 0 },
  test: { environment: "jsdom", globals: true, css: false },
});
