/** Validate shared error-tracking configuration. */
const commitPattern = /^[a-f0-9]{40}$/;

/** Return an allowlisted release SHA or undefined. */
export function releaseSha(value: unknown): string | undefined {
  return typeof value === "string" && commitPattern.test(value) ? value : undefined;
}

/** Parse and validate an allowed Sentry DSN, or return undefined. */
export function sentryDsn(value: string | undefined): URL | undefined {
  if (!value?.trim()) return;
  try {
    const url = new URL(value.trim());
    if (url.protocol === "https:" && /^[a-f0-9]+$/i.test(url.username) && !url.password
      && /\/\d+$/.test(url.pathname) && !url.search && !url.hash) return url;
  } catch {
    return;
  }
}
