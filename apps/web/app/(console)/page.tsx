import { UniverseList } from "@/components/canon/universe-list";
import { ResumeJourneys } from "@/components/lab/resume-journeys";

export default function Home() {
  return (
    <div className="space-y-8 p-8">
      <header>
        <h1 className="text-2xl font-semibold">Univers et séries</h1>
        <p className="text-sm text-ink-muted">
          Dépenses du mois et file de revue en attente apparaîtront ici.
        </p>
      </header>
      <ResumeJourneys />
      <UniverseList />
    </div>
  );
}
