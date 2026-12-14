/** Citation attribution and links for approved source URL patterns. */
import { ExternalLink } from "lucide-react";
import type { Citation } from "../../types/reports";

const citationSources: Record<string, { label: string; link?: string; url?: RegExp }> = {
  youtube: { label: "YouTube", link: "Source video", url: /^https:\/\/www\.youtube\.com\/watch\?v=[A-Za-z0-9_-]{11}$/ },
  hacker_news: { label: "Hacker News", link: "View on Hacker News", url: /^https:\/\/news\.ycombinator\.com\/item\?id=[0-9]{1,16}$/ },
  app_store: { label: "App Store", link: "View on App Store", url: /^https:\/\/apps\.apple\.com\/in\/app\/id[0-9]{1,16}$/ },
  play_store: { label: "Play Store", link: "View on Play Store", url: /^https:\/\/play\.google\.com\/store\/apps\/details\?id=[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+$/ },
  dataset: { label: "Offline dataset" },
  stack_exchange: {
    label: "Stack Exchange", link: "View original post",
    url: /^https:\/\/(?:stackoverflow\.com|superuser\.com|askubuntu\.com|(?:apple|devops|cooking|fitness|money|travel)\.stackexchange\.com)\/[qa]\/[0-9]{1,16}$/,
  },
  bluesky: {
    label: "Bluesky", link: "View original post",
    url: /^https:\/\/bsky\.app\/profile\/[a-z0-9-]+(?:\.[a-z0-9-]+)+\/post\/[A-Za-z0-9_-]{1,64}$/,
  },
  mastodon: {
    label: "Mastodon", link: "View original post",
    url: /^https:\/\/(?:[a-z0-9-]+\.)+[a-z][a-z0-9-]+\/(?:@[A-Za-z0-9_.-]+\/|users\/[A-Za-z0-9_.-]+\/statuses\/)\d{1,30}$/,
  },
};

/** Render the excerpt and attribution with an allowlisted source link when available. */
export function CitationQuote({ citation, name, recorded }: { citation: Citation; name: string; recorded?: boolean }) {
  const source = citation.source ?? "youtube";
  const metadata = Object.hasOwn(citationSources, source) ? citationSources[source] : undefined;
  const link = source === "youtube" && citation.quote === null ? "View on YouTube" : metadata?.link;
  const license = /^CC BY-SA (2\.5|3\.0|4\.0)$/.exec(citation.license_name ?? "")?.[1];
  const showDemo = citation.is_fixture && citation.quote !== null;
  return <div className="quote">
    {citation.quote !== null && <blockquote>{citation.quote}</blockquote>}
    {source === "founder" && <span className="chip citation-source">Your data</span>}
    {!recorded && citation.source && metadata && <span className="chip citation-source">{metadata.label}</span>}
    {!recorded && (source === "app_store" || source === "play_store") && citation.quote !== null && citation.rating != null && <span className="chip citation-source">{citation.rating}/5 stars</span>}
    {source === "stack_exchange" && !citation.is_fixture && <p>
      {citation.author && <>{citation.author} </>}
      via Stack Exchange (<a href={license ? `https://creativecommons.org/licenses/by-sa/${license}/` : "https://stackoverflow.com/help/licensing"}
        target="_blank" rel="noreferrer">CC BY-SA</a>)
      {citation.quote !== null && " · Edited excerpt"}
    </p>}
    {showDemo && <span className="chip">Demo fixture</span>}
    {metadata?.url?.test(citation.video_url) && !showDemo && (source === "youtube" || !citation.is_fixture) &&
      <a href={citation.video_url} target="_blank" rel="noreferrer">
        {link} <span className="sr-only">for {name} (opens in a new tab)</span><ExternalLink size={13} />
      </a>}
  </div>;
}
