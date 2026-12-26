/**
 * Edge Browser PA-BKT + Ebbinghaus Decay + Offline CRDT Queue Engine (0ms network latency).
 * Mirrors Rust knowledge-engine-rs math locally in browser memory/localStorage until synced via /api/v1/events/crdt-sync.
 */

export interface OfflineCrdtEvent {
  idempotency_key: string;
  student_id: string;
  course_id: string;
  source_team: "PORTAL_UI";
  event_type: string;
  modality: "quiz" | "lab" | "tutor_check";
  occurred_at: string;
  normalized_score: number;
  concept_attributions: { concept_id: string; weight: number }[];
  evidence: Record<string, unknown>;
}

const STORAGE_KEY = "pals_team1_offline_crdt_queue_v1";

export function applyLocalDecay(mPrev: number, decayLambda: number, deltaDays: number): number {
  if (deltaDays <= 0) return Math.min(0.99, Math.max(0.01, mPrev));
  const mFloor = 0.25 * mPrev;
  return Math.min(0.99, Math.max(0.01, mFloor + (mPrev - mFloor) * Math.exp(-decayLambda * deltaDays)));
}

export function edgePredictMastery(mPrev: number, score: number, pLearn = 0.22): number {
  // A lower score counts for less, as in the engine: one failed try is weak evidence.
  const blended = mPrev + (score < mPrev ? 0.25 : 0.75) * (score - mPrev);
  const next = blended + (1.0 - blended) * pLearn * score;
  return Math.round(Math.min(0.99, Math.max(0.01, next)) * 1000) / 1000;
}

export function loadOfflineQueue(): OfflineCrdtEvent[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    return raw ? (JSON.parse(raw) as OfflineCrdtEvent[]) : [];
  } catch {
    return [];
  }
}

export function enqueueOfflineEvent(ev: OfflineCrdtEvent): OfflineCrdtEvent[] {
  const next = [...loadOfflineQueue(), ev];
  if (typeof window !== "undefined") {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
  }
  return next;
}

export function clearOfflineQueue(): void {
  if (typeof window !== "undefined") {
    window.localStorage.removeItem(STORAGE_KEY);
  }
}
