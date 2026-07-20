import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    // Локальная разработка: фронт на 5173, API — на 8080 (docker-compose.dev.yml).
    proxy: {
      "/api": { target: "http://localhost:8080", changeOrigin: true },
    },
  },
  build: {
    outDir: "dist",
    // sourcemap раздувает сборку и отдаёт исходники в браузер — в проде не нужен.
    sourcemap: false,
    chunkSizeWarningLimit: 900,
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (!id.includes("node_modules")) return undefined;
          // Mantine — самая тяжёлая зависимость, выносим отдельно.
          if (id.includes("@mantine")) return "mantine";
          // React НЕ отделяем: получается циклический чанк.
          return "vendor";
        },
      },
    },
  },
});
