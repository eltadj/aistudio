import { UniverseList } from "@/components/canon/universe-list";

export default function Home() {
  return (
    <div className="space-y-6 p-8">
      <header>
        <h1 className="text-2xl font-semibold">Univers et séries</h1>
        <p className="text-sm text-neutral-400">
          Dépenses du mois et file de revue en attente apparaîtront ici.
        </p>
      </header>
      <UniverseList />
    </div>
  );
}
