const commitPattern = /^[a-f0-9]{40}$/;

export function releaseSha(value: unknown): string | undefined {
  return typeof value === "string" && commitPattern.test(value) ? value : undefined;
}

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
