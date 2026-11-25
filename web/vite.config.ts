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
    // exceljs (кнопка «⤓ Excel», отдельный ленивый чанк) — ~940 КБ после минификации:
    // порог предупреждения поднят, чтобы билд не шумел про осознанно ленивый чанк.
    chunkSizeWarningLimit: 1000,
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (!id.includes("node_modules")) return undefined;
          // Mantine — самая тяжёлая зависимость, выносим отдельно.
          if (id.includes("@mantine")) return "mantine";
          // exceljs (~0,5 МБ) нужен только кнопке «⤓ Excel» экрана «План выпуска»:
          // грузится динамическим импортом по клику (plan/exportExcel.ts) — отдельный
          // чанк, старт экрана не оплачивает.
          if (id.includes("exceljs")) return "exceljs";
          // React НЕ отделяем: получается циклический чанк.
          return "vendor";
        },
      },
    },
  },
});
