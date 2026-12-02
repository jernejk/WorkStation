import { AzureUsageCard, CopilotCreditsCard, CoworkCreditsCard } from "../components/Credits";
import { setAllSections } from "../components/CollapsibleCard";
import { hashTarget, useLandOn } from "../lib/land";

/** How fast the AI allowances are going, and what WorkStation's Azure subscription is costing. */
export default function TokenBurnPage() {
  // Links from the sidebar's usage meters (#cowork, #copilot, #azure) land on their card.
  useLandOn(true, hashTarget);
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold">Token burn</h1>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            How fast your Copilot Cowork and GitHub Copilot allowances are going, and what Azure is costing this month.
          </p>
        </div>
        <div className="flex gap-3 text-sm">
          <button type="button" className="text-brand-700 hover:underline dark:text-brand-300" onClick={() => setAllSections(true)}>
            Expand all
          </button>
          <button type="button" className="text-brand-700 hover:underline dark:text-brand-300" onClick={() => setAllSections(false)}>
            Collapse all
          </button>
        </div>
      </div>
      <CoworkCreditsCard />
      <CopilotCreditsCard />
      <AzureUsageCard />
    </div>
  );
}
