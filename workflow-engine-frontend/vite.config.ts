import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv } from "vite";

export default defineConfig(({ mode }) => {
  // Hosted builds (Vercel sets VERCEL=1) must name the deployed API: the client's localhost
  // default only suits local development, and the value is fixed into the bundle at build time.
  const env = loadEnv(mode, ".", ["VITE_", "VERCEL"]);
  const apiBaseUrl = env.VITE_API_BASE_URL?.trim();
  if (env.VERCEL && (!apiBaseUrl || /\/\/(localhost|127\.0\.0\.1)\b/.test(apiBaseUrl))) {
    throw new Error("Set VITE_API_BASE_URL to the deployed API URL before building on Vercel.");
  }

  return {
    plugins: [react(), tailwindcss()],
    // The backend allows this exact origin (CORS_ORIGINS), so never silently move ports.
    server: { port: 5173, strictPort: true },
  };
});
