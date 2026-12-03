import type { Metadata } from "next";
import Link from "next/link";
import type { ReactNode } from "react";
import "./globals.css";

export const metadata: Metadata = {
  title: "Crowd Mind",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>
        {children}
        <footer className="site-footer"><Link href="/privacy">Privacy</Link> <Link href="/status">Status</Link></footer>
      </body>
    </html>
  );
}
