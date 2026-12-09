import { defineConfig } from "vite";
export default defineConfig({
  base: "/studio/",
  server: { proxy: { "/api": "http://127.0.0.1:8000" } },
  build: {
    rollupOptions: {
      output: {
        manualChunks(id) {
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
