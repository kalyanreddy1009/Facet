import type { Metadata } from "next";
import CutPage from "./PageClient";

export const metadata: Metadata = { title: "Edit facet" };

export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  // Keyed so moving between two facets never carries one's state to the other.
  return <CutPage key={id} id={id} />;
}
