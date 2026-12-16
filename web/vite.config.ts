import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";

// 开发时前端跑在 5173，接口代理到后端 8000；生产由 FastAPI 直接托管 dist。
// `vite build --mode pages` 产出纯静态演示站（GitHub Pages），接口由浏览器内的示例数据代答，见 src/demo/mock.ts。
// `npm run build:tencent` 用命令行参数把 base 换成 /xumai/，产物放腾讯云 CloudBase 的同名子目录。
const PAGES_BASE = "/novelagent-xumai/";

/** 演示站里真实存在的前端地址。静态托管没有 SPA 回退，各放一份 index.html，刷新或直接打开才不会 404。 */
const DEMO_ROUTES = ["shelf", "book/b_demo_hlm"];

/** GitHub Pages 没有 SPA 回退：复制一份 404.html，并关掉 Jekyll 处理。 */
function pagesFallback(): Plugin {
  return {
    name: "xumai-pages-fallback",
    apply: "build",
    enforce: "post",
    generateBundle(_, bundle) {
      const index = bundle["index.html"];
      if (index && index.type === "asset") {
        for (const fileName of ["404.html", ...DEMO_ROUTES.map((route) => `${route}/index.html`)]) {
          this.emitFile({ type: "asset", fileName, source: index.source });
        }
      }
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
