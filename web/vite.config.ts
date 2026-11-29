import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";

// 开发时前端跑在 5173，接口代理到后端 8000；生产由 FastAPI 直接托管 dist。
// `vite build --mode pages` 产出纯静态演示站（GitHub Pages），接口由浏览器内的示例数据代答，见 src/demo/mock.ts。
const PAGES_BASE = "/novelagent-xumai/";

/** GitHub Pages 没有 SPA 回退：复制一份 404.html，并关掉 Jekyll 处理。 */
function pagesFallback(): Plugin {
  return {
    name: "xumai-pages-fallback",
    apply: "build",
    enforce: "post",
    generateBundle(_, bundle) {
      const index = bundle["index.html"];
      if (index && index.type === "asset") this.emitFile({ type: "asset", fileName: "404.html", source: index.source });
      this.emitFile({ type: "asset", fileName: ".nojekyll", source: "" });
    },
  };
}

export default defineConfig(({ mode }) => {
  const pages = mode === "pages";
  return {
    base: pages ? PAGES_BASE : "/",
    plugins: [react(), ...(pages ? [pagesFallback()] : [])],
    build: { outDir: pages ? "dist-pages" : "dist" },
    server: {
      port: 5173,
      proxy: { "/api": "http://127.0.0.1:8000" },
      // 演示模式读取 server/demo 下的示例 JSON；其余仓库目录仍不对开发服务器开放。
      fs: { allow: [".", "../server/demo"] },
    },
  };
});
