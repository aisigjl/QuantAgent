import { defineConfig } from "vite";
import { readFileSync } from "node:fs";
import { createHash } from "node:crypto";
export default defineConfig({
  base: "/",
  plugins: [{
    name: "quantagent-static-shell",
    generateBundle(_, bundle) {
      const assets = Object.keys(bundle).filter((name) => /\.(js|css)$/.test(name)).map((name) => "/" + name).sort();
      const template = readFileSync(new URL("./service-worker.js", import.meta.url), "utf8");
      const digest = createHash("sha256").update(JSON.stringify(assets)).update(template);
      for (const name of ["manifest.json", "icons/quantagent.svg", "icons/icon-192.png", "icons/icon-512.png", "icons/apple-touch-icon.png"]) {
        digest.update(readFileSync(new URL("./public/" + name, import.meta.url)));
      }
      const version = digest.digest("hex").slice(0, 16);
      const source = template
        .replace("__BUILD_VERSION__", version)
        .replace("__PRECACHE_ASSETS__", JSON.stringify(assets));
      this.emitFile({ type: "asset", fileName: "sw.js", source });
    },
  }],
  server: { proxy: { "/api": "http://127.0.0.1:8000" } },
  build: {
    rollupOptions: {
      // The React Flow entry declares a Next.js client boundary. Studio is a client-only SPA.
      onwarn(warning, warn) {
        if (warning.code === "MODULE_LEVEL_DIRECTIVE" && (warning.id?.includes("/@xyflow/react/") || warning.id?.includes("/react-router/") || warning.id?.includes("/lucide-react/")) && warning.message.includes("use client")) return;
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
