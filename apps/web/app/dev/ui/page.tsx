import type { Metadata } from "next";
import { Gallery } from "./gallery";

export const metadata: Metadata = { title: "Galerie de composants · AI Animation Studio" };

/** S21 (docs/plan.md 17.5): every component in every state; the base of visual captures. */
export default function DevUiPage() {
  return <Gallery />;
}
