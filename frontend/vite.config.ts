import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  base: "/",
  plugins: [react()],
  server: {
    port: 5173,
    fs: { allow: [".."] }, // docs/*.md are imported as raw text
    proxy: {
      "/api": "http://127.0.0.1:8184",
      "/ws": { target: "ws://127.0.0.1:8184", ws: true },
      "/mcp": "http://127.0.0.1:8184",
      "/tmf-api": "http://127.0.0.1:8184",
    },
  },
  build: { outDir: "dist", emptyOutDir: true },
});