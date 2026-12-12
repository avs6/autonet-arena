import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  base: "/app/",
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:8184",
      "/ws": { target: "ws://127.0.0.1:8184", ws: true },
      "/mcp": "http://127.0.0.1:8184",
      "/tmf-api": "http://127.0.0.1:8184",
    },
  },
  build: { outDir: "dist", emptyOutDir: true },
});