/** Application shell and root metadata for all routes. */
import type { Metadata } from "next";
import { SiteFooter } from "../../components/site-footer";
import { connection } from "next/server";
import type { ReactNode } from "react";
import "../globals.css";

export const metadata: Metadata = {
  title: "Crowd Mind",
};

/** Render route children in the shared application shell with the request nonce. */
export default async function RootLayout({ children }: { children: ReactNode }) {
  // Next needs the incoming CSP to apply its nonce to hydration scripts.
  if (process.env.NODE_ENV !== "development") await connection();
  return (
    <html lang="en">
      <body>
        {children}
        <SiteFooter />
      </body>
    </html>
  );
}
