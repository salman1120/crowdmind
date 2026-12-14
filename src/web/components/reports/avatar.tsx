/** Initial badge shared by customer and learner reports. */

/** Render the uppercase initial for the supplied persona name. */
export function Avatar({ name }: { name: string }) {
  return <span className="avatar" aria-hidden="true">{Array.from(name.trim())[0]?.toUpperCase() || "?"}</span>;
}
