import "@fontsource/noto-serif-sc/500.css";
import "@fontsource/noto-serif-sc/700.css";
import "./styles.css";
import "./workspace.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Link, Route, Routes } from "react-router-dom";
import { BookPage } from "./pages/BookPage";
import { Landing } from "./pages/Landing";
import { Library } from "./pages/Library";
import { Empty, Toaster } from "./ui";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter basename={import.meta.env.BASE_URL.replace(/\/$/, "")}>
      <Routes>
        <Route path="/" element={<Landing />} />
        <Route path="/shelf" element={<Library />} />
        <Route path="/book/:id" element={<BookPage />} />
        <Route path="*" element={<div className="page"><Empty title="这一页不存在" action={<Link className="btn primary" to="/shelf">回到书架</Link>} /></div>} />
      </Routes>
      <Toaster />
    </BrowserRouter>
  </StrictMode>,
);
