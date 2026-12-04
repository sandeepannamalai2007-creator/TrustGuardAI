import { api } from "./api";
import { usePoll } from "./usePoll";

/** The policy's accept threshold (falls back to 50 until loaded). */
export function useThreshold(): number {
  const { data } = usePoll((signal) => api.policy(signal), 60_000);
  return data?.accept_threshold ?? 50;
}
