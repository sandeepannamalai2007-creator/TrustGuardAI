import type { SecurityState } from "@/lib/api";
import { STATE_LABEL, STATE_TONE } from "@/lib/format";
import { Badge } from "./ui/badge";

export function StateBadge({ state, enrolling }: { state: SecurityState; enrolling?: boolean }) {
  if (enrolling && state === "NORMAL") return <Badge tone="info">Enrolling</Badge>;
  return <Badge tone={STATE_TONE[state]}>{STATE_LABEL[state]}</Badge>;
}
