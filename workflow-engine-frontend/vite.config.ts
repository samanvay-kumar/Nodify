import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // The backend allows this exact origin (CORS_ORIGINS), so never silently move ports.
  server: { port: 5173, strictPort: true },
});
