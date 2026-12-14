/** Static document shell for the public replay. */
import type { ReactNode } from "react";
import "../globals.css";
import { SiteFooter } from "../../components/site-footer";

/** Serve the replay without the signed-in workspace's request dependencies. */
export default function DemoLayout({ children }: { children: ReactNode }) {
  return <html lang="en"><body>
    {children}
    <SiteFooter />
  </body></html>;
}
