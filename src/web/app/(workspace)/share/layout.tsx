/** Metadata and layout for public share links. */
import type { Metadata } from "next";
import type { ReactNode } from "react";

export const metadata: Metadata = {
  title: "Shared report · Crowd Mind",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

/** Render share-route children under the route's metadata. */
export default function ShareLayout({ children }: { children: ReactNode }) {
  return children;
}
