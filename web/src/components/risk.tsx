import { Badge } from "@/components/ui/badge";

/** A vandalism risk score, always labelled as an automated estimate. */
export function RiskBadge({ score, threshold }: { score: number | null; threshold?: number | null }) {
  if (score === null || score === undefined) return <span className="text-xs text-slate-400">not scored</span>;
  const high = threshold !== null && threshold !== undefined && score >= threshold;
  return (
    <Badge variant={high ? "danger" : "default"} title="Automated estimate of the chance this edit gets reverted">
      {Math.round(score * 100)}% revert risk
    </Badge>
  );
}

export const RISK_NOTE =
  "Risk scores are automated estimates of the chance an edit gets reverted. They are not accusations and say nothing about the person who made the edit.";
