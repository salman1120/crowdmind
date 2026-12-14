/** Static document shell for the public replay. */
import type { ReactNode } from "react";
import "../globals.css";

/** Serve the replay without the signed-in workspace's request dependencies. */
export default function DemoLayout({ children }: { children: ReactNode }) {
  return <html lang="en"><body>
    {children}
    <footer className="site-footer"><a href="/privacy">Privacy</a></footer>
  </body></html>;
}
