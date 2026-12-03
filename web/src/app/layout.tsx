import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "inno-scout · AI 服务健康与安全巡查台",
  description: "AI-powered automated patrol bot dashboard for internal service health and security",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-CN">
      <body className="bg-white text-slate-900 antialiased">{children}</body>
    </html>
  );
}
