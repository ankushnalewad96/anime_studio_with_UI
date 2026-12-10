import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In development, send /api and /files to the backend on port 8000.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 3000,
    proxy: { "/api": "http://localhost:8000", "/files": "http://localhost:8000" },
  },
});
