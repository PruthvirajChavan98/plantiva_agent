import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = fileURLToPath(new URL(".", import.meta.url));

export default defineConfig({
  // Assets are served by FastAPI's StaticFiles at /widget/static/*
  // — all generated URLs must carry that prefix.
  base: "/widget/static/",
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: { "@": resolve(__dirname, "src") },
  },
  build: {
    // In dev + CI we compile directly into FastAPI's existing
    // StaticFiles mount. The Docker multi-stage build sets
    // `PLANTIVA_WIDGET_OUT=/widget-dist` because the backend's `app/`
    // tree isn't mounted in the frontend-builder stage.
    outDir:
      process.env.PLANTIVA_WIDGET_OUT ?? resolve(__dirname, "../../app/widget/static"),
    emptyOutDir: true,
    rollupOptions: {
      input: {
        widget: resolve(__dirname, "index.html"),
      },
      output: {
        entryFileNames: "assets/plantiva-[hash].js",
        chunkFileNames: "assets/[name]-[hash].js",
        assetFileNames: "assets/[name]-[hash][extname]",
      },
    },
    sourcemap: true,
    reportCompressedSize: true,
    // Bundle budget: 80 KB **gzipped** for the entry chunk (React + app).
    // Rolldown's warning uses RAW minified size; 300 KB raw ≈ 80 KB
    // gzipped for typical React entry chunks. CI enforces the real
    // gzipped budget via a grep on `pnpm build` output.
    chunkSizeWarningLimit: 300,
    cssCodeSplit: false,
    minify: "esbuild",
    target: "es2022",
  },
  server: {
    port: 5173,
    strictPort: true,
  },
});
