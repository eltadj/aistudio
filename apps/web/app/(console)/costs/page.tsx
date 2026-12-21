import { Suspense } from "react";
import { CostsScreen } from "@/components/costs/costs-screen";

/** S17 Costs (docs/plan.md 17.5; ST-12): estimated, reserved, billed, and corrections. */
export default function CostsPage() {
  return (
    <Suspense>
      <CostsScreen />
    </Suspense>
  );
}
