import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react-swc";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, ".", "");
  const backend = env.POLICYKIT_BACKEND_URL || "http://127.0.0.1:8000";
  const proxy = Object.fromEntries(
    [
      "/api",
      "/main",
      "/logout",
      "/auth",
      "/authenticate_user",
      "/authorize_platform",
      "/slack",
      "/discord",
      "/reddit",
      "/discourse",
      "/github",
      "/opencollective",
    ].map((path) => [path, { target: backend, changeOrigin: true }]),
  );
  return {
    plugins: [react(), tailwindcss()],
    server: { host: "127.0.0.1", port: 5173, strictPort: true, proxy },
    preview: { host: "127.0.0.1", port: 5173, strictPort: true, proxy },
    build: { outDir: "dist" },
  };
});
