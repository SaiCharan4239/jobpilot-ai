import type { Metadata } from "next";
import { Toaster } from "sonner";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "JobPilot AI", template: "%s | JobPilot AI" },
  description: "Your job search, from profile to offer.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className="antialiased">
      <body>
        {children}
        <Toaster position="top-right" theme="system" richColors closeButton />
      </body>
    </html>
  );
}
