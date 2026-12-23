import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";
import { VitePWA } from "vite-plugin-pwa";

// In development, the API runs separately (`tallied serve`); proxy /api to it.
const api = (globalThis as { process?: { env: Record<string, string | undefined> } }).process?.env.TALLIED_API ?? "http://127.0.0.1:8000";

// `--mode demo`: the public demo on the home page (src/demo/), static files for any folder.
export default defineConfig(({ mode }) => ({
  base: mode === "demo" ? "./" : "/",
  plugins: [
    react(),
    tailwindcss(),
    mode !== "demo" && VitePWA({
      registerType: "autoUpdate",
      includeAssets: ["favicon.svg"],
      manifest: {
        name: "Tallied",
        short_name: "Tallied",
        description: "Your finances, tallied.",
        theme_color: "#0b0e13",
        background_color: "#0b0e13",
        display: "standalone",
        start_url: "/",
        icons: [
          { src: "icon-192.png", sizes: "192x192", type: "image/png" },
          { src: "icon-512.png", sizes: "512x512", type: "image/png" },
          { src: "icon-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
        ],
      },
      workbox: {
        // Never cache API responses: financial data stays fresh and on the server.
        navigateFallbackDenylist: [/^\/api\//, /^\/mcp$/, /^\/\.well-known\//],
        runtimeCaching: [],
      },
    }),
  ],
  server: { proxy: { "/api": api } },
  resolve: { alias: { "@": new URL("./src", import.meta.url).pathname } },
  build: {
    outDir: mode === "demo" ? "dist-demo" : "dist",
    rollupOptions: {
      output: {
        // Charts are big and change rarely: their own chunk caches across app updates.
        manualChunks: (id: string) =>
          /node_modules\/(recharts|d3-|victory-vendor|@reduxjs|react-redux|immer)/.test(id) ? "charts" : undefined,
      },
    },
  },
}));
