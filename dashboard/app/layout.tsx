import type { Metadata } from "next";
import "./globals.css";
import SiteFooter from "./site-footer";
import SiteHeader from "./site-header";

export const metadata: Metadata = {
  title: { default: "Awaaz Setu — Citizen Grievance Service", template: "%s · Awaaz Setu" },
  description: "Report civic problems by voice in your own language and get a ticket number for follow-up.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="flex min-h-screen flex-col bg-slate-100 font-sans text-slate-900">
        <SiteHeader />
        <div id="main-content" tabIndex={-1} className="flex-1 outline-none">
          {children}
        </div>
        <SiteFooter />
      </body>
    </html>
  );
}
