export type Variance = {
  id: string; name: string; period: string; currency: string; customer_id: string;
  plan: string | null; actual: string | null; variance: string | null; percentage: string | null;
  direction: string | null; coverage: string; baseline_flag: string | null; material: boolean;
  review_state: string;
};
export type Review = {id: string; draft_id: string; state: string; reason: string; timestamp: string};
export type Detail = Variance & {
  active: boolean; products: Record<string, string>;
  plan_source: {locator: string; upload_id: string} | null;
  actual_sources: {locator: string; upload_id: string; amount: string; revenue_date: string}[];
  investigations: CaseRef[]; review_history: Review[];
};
export type Upload = {
  id: string; filename: string; status: string; kind: string; currency: string; total: string | null;
  period: string | null; row_count: number; issue_count: number; active_snapshot: string | null;
};
export type Issue = {code: string; detail: string; locator?: string; requires_ack?: boolean};
export type CaseRef = {id: string; job_id: string; cutoff?: string};
export type Draft = {
  outcome: string; confidence: string; summary: string; news: string; mode: string; cutoff: string;
  drivers: {category: string; claim: string; evidence_ids: string[]}[];
  limitations: string[]; conflicts: string[];
};
export type Evidence = {kind: string; title: string; locator: string; date: string | null; text: string; status?: string};
export type VariancePage = {
  items: Variance[]; next_cursor: string | null; snapshot_id: string | null;
  totals: {plan: string; actual: string; variance: string; percentage: string | null; comparable: number; currency: string} | null;
};
export type Job = {status: string; result?: {error?: string; conflict?: string}};

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch('/api/v1' + path, init);
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(body?.detail?.code?.replaceAll('_', ' ') || `Request failed (${response.status})`);
  }
  return response.json();
}

export function post<T>(path: string, data: unknown): Promise<T> {
  return api(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data)});
}

export async function waitForJob(id: string, onStatus: (status: string) => void) {
  for (let count = 0; count < 180; count++) {
    const job = await api<Job>('/jobs/' + id);
    onStatus(job.status);
    if (job.status === 'done' && !job.result?.conflict) return;
    if (job.status === 'done' || job.status === 'failed')
      throw new Error((job.result?.error || job.result?.conflict || 'Job failed').replaceAll('_', ' '));
    await new Promise(resolve => setTimeout(resolve, 1000));
  }
  throw new Error('The job is still pending. Open it again to check its status.');
}

export function decimal(value: string | null, places = 2): string {
  if (value === null) return '—';
  const [whole, fraction = ''] = value.replace(/^-/, '').split('.');
  const padded = fraction.padEnd(places + 1, '0');
  const decimalPart = padded.slice(0, places);
  let scaled = BigInt(whole + decimalPart);
  const nextDigit = Number(padded[places]);
  if (nextDigit > 5 || (nextDigit === 5 && (/[1-9]/.test(padded.slice(places + 1)) || scaled % 2n !== 0n))) scaled++;
  const digits = scaled.toString().padStart(places + 1, '0');
  return (value.startsWith('-') && scaled ? '−' : '') + digits.slice(0, -places)
    .replace(/\B(?=(\d{3})+(?!\d))/g, ',') + '.' + digits.slice(-places);
}
