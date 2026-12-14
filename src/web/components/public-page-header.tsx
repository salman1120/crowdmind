/** Header for public service and policy pages. */
import { ArrowLeft } from "lucide-react";

/** Show the page title, summary, and a link back to the workspace. */
export function PublicPageHeader({ title, description }: { title: string; description: string }) {
  return <header className="public-page-header">
    <a className="public-back" href="/"><ArrowLeft size={16} aria-hidden="true" /> Back to Crowd Mind</a>
    <h1>{title}</h1>
    <p>{description}</p>
  </header>;
}
