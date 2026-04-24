import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = fileURLToPath(new URL(".", import.meta.url));

export default defineConfig({
  // Assets served by FastAPI's StaticFiles at /staff/static/*.
  // Generated URLs carry that prefix so the SPA loads under /staff/.
  base: "/staff/static/",
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: { "@": resolve(__dirname, "src") },
  },
  build: {
    // Host: compile into FastAPI's StaticFiles mount.
    // Docker frontend-builder: overrides via `PLANTIVA_DASHBOARD_OUT`
    // because backend `app/` is not mounted in that stage.
    outDir:
      process.env.PLANTIVA_DASHBOARD_OUT ??
      resolve(__dirname, "../../app/dashboard/static"),
    emptyOutDir: true,
    rollupOptions: {
      input: {
        dashboard: resolve(__dirname, "index.html"),
      },
      output: {
        entryFileNames: "assets/dashboard-[hash].js",
        chunkFileNames: "assets/[name]-[hash].js",
        assetFileNames: "assets/[name]-[hash][extname]",
      },
    },
    sourcemap: true,
    reportCompressedSize: true,
    // Bundle budget: 150 KB gzipped for the entry chunk (React + React
    // Query + React Table + Radix + Tailwind). Dashboard is a staff
    // tool, not a customer-facing widget, so the budget is looser than
    // the widget's 80 KB. Rolldown's warning is raw minified size; 500
    // KB raw ≈ 150 KB gzipped for a React-Query + React-Table bundle.
    chunkSizeWarningLimit: 500,
    cssCodeSplit: false,
    minify: "esbuild",
    target: "es2022",
  },
  server: {
    port: 5174,
    strictPort: true,
  },
});
