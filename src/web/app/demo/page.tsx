/** Public, prerecorded simulation route. */
import type { Metadata } from "next";
import { DemoWorkspace } from "../../components/demo-workspace";

export const metadata: Metadata = {
  title: "Demo · Crowd Mind",
  description: "Replay recorded Crowd Mind simulations without signing in.",
};

/** Render the static workspace and its locally bundled replays. */
export default function DemoPage() {
  return <DemoWorkspace />;
}
