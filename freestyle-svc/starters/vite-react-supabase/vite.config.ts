import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Atlas preview: the Freestyle boot script exports HOST=0.0.0.0 and PORT=<mapped dev port>, and the
// VM's domain (preview-<vmId>.style.dev) proxies to that port. Vite must therefore bind 0.0.0.0 on
// PORT and ACCEPT the .style.dev host header (Vite >=5 blocks unknown hosts by default → 403/blank
// preview). allowedHosts:true keeps this working for any generated app without per-preview config.
export default defineConfig({
  plugins: [react()],
  server: {
    host: true,
    port: Number(process.env.PORT) || 3000,
    strictPort: true,
    allowedHosts: true,
  },
});
