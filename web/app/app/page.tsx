import type { Metadata } from "next";
import App from "@/components/app/App";

export const metadata: Metadata = {
  title: "WhoKnows",
  description: "Your teams, your questions, and the requests waiting on your yes.",
  robots: { index: false }, // signed-in screens: nothing here for a search engine
};

export default function AppPage() {
  return <App />;
}
