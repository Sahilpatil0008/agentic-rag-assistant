import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The browser only ever calls /api/*. In development Vite forwards that to the backend, in Docker nginx does.
const proxy = { "/api": { target: process.env.BACKEND_URL || "http://127.0.0.1:8000", changeOrigin: true } };

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { port: 5173, proxy },
  preview: { port: 5173, proxy },
  build: { chunkSizeWarningLimit: 900 },
});
