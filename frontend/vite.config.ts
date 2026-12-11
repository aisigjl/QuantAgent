import { defineConfig } from "vite";
export default defineConfig({
  base: "/",
  server: { proxy: { "/api": "http://127.0.0.1:8000" } },
  build: {
    rollupOptions: {
      // The React Flow entry declares a Next.js client boundary. Studio is a client-only SPA.
      onwarn(warning, warn) {
        if (warning.code === "MODULE_LEVEL_DIRECTIVE" && (warning.id?.includes("/@xyflow/react/") || warning.id?.includes("/react-router/")) && warning.message.includes("use client")) return;
        warn(warning);
      },
      output: {
        manualChunks(id) {
          if (/\/node_modules\/(lightweight-charts|fancy-canvas)\//.test(id)) return "chart-vendor";
          if (/\/node_modules\/(react|react-dom|scheduler)\//.test(id))
            return "vendor-react";
          if (id.includes("/node_modules/@xyflow/")) return "vendor-flow";
          if (id.includes("/node_modules/recharts/")) return "vendor-charts";
          if (
            /\/node_modules\/(d3-|victory-vendor|recharts-scale|decimal\.js)/.test(
              id,
            )
          )
            return "vendor-scales";
        },
      },
    },
  },
});
