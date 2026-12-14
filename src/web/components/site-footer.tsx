/** Shared footer for public pages and the workspace. */

/** Render public navigation using ordinary links so the demo stays network-free until navigation. */
export function SiteFooter() {
  return <footer className="site-footer">
    <div className="site-footer-inner">
      <span className="footer-brand">Crowd Mind</span>
      <nav aria-label="Footer">
        <a href="/privacy">Privacy</a>
        <a href="/status">Status</a>
      </nav>
    </div>
  </footer>;
}
