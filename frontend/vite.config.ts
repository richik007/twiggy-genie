import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// "npm run dev" serves the page on port 5173 and passes API calls on to the Python server.
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": "http://127.0.0.1:8000", "/mcp": "http://127.0.0.1:8000" } },
});
