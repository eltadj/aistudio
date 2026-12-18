export default function Home() {
  return (
    <div className="space-y-6 p-8">
      <header>
        <h1 className="text-2xl font-semibold">Univers et séries</h1>
        <p className="text-sm text-neutral-400">
          Dépenses du mois et file de revue en attente apparaîtront ici.
        </p>
      </header>
      <section className="rounded-xl border border-dashed border-neutral-800 p-6 text-sm text-neutral-500">
        Aucun univers pour l&apos;instant. Lancez <code>scripts/seed_demo_universe.py</code> pour
        créer « Moon Laundromat ».
      </section>
    </div>
  );
}
