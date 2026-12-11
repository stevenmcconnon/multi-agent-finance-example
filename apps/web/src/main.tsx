import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import AppShell from "@/components/AppShell";
import AuthCallbackPage from "@/pages/AuthCallbackPage";
import ChatPage from "@/pages/ChatPage";
import ClosePage from "@/pages/ClosePage";
import DocumentsPage from "@/pages/DocumentsPage";
import HomePage from "@/pages/HomePage";
import LoginPage from "@/pages/LoginPage";
import ReplayPage from "@/pages/ReplayPage";
import "./index.css";

// The shell gives every page the full width; each page sets its own (the close page is a three-column workspace).
createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <AppShell>
        <Routes>
          <Route path="/" element={<LoginPage />} />
          <Route path="/home" element={<HomePage />} />
          <Route path="/chat" element={<ChatPage />} />
          <Route path="/close" element={<ClosePage />} />
          <Route path="/threads/:id" element={<ReplayPage />} />
          <Route path="/documents" element={<DocumentsPage />} />
          <Route path="/auth/callback" element={<AuthCallbackPage />} />
        </Routes>
      </AppShell>
    </BrowserRouter>
  </StrictMode>,
);
