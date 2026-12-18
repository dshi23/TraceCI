export type Status = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';
export type Mode = 'demo' | 'model';
export interface RunEvent { id: string | number; created_at: string; kind: string; title: string; detail: string }
export type Decision = 'approved' | 'rejected';
export interface Investigation {
  patch_sha256?: string;
  review_status?: 'pending' | Decision;
  review?: { decision: Decision; reviewer: string; reviewed_at: string; comment: string; sha256: string } | null;
  id: string;
  status: Status;
  phase: string;
  repository: string;
  commit_sha: string;
  branch: string;
  title: string;
  created_at: string;
  updated_at: string;
  scenario: string;
  mode: Mode;
  source?: string;
  events?: RunEvent[];
  patch?: string;
  diagnosis?: string;
  tests_before?: string;
  tests_after?: string;
  metrics?: { duration_seconds: number; tool_calls: number };
  error?: string;
}
export interface Health { database: 'postgresql' | 'sqlite'; queue: 'redis' | 'embedded'; provider: "openai" | "anthropic" | "deepseek"; model_name: string | null; repair_repos: string[]; worker_alive: boolean; status: string; execution_mode: string; model_configured: boolean }
export interface Scenario { id: string; name: string; description: string }

export async function api<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, {
    ...options,
    headers: { 'Content-Type': 'application/json', ...options?.headers },
  });
  if (response.status === 401 && path !== '/auth/session') location.replace('/?auth=expired');
  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    try {
      const body = await response.json();
      message = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail || body);
    } catch { /* A proxy can return an empty response while the API starts. */ }
    throw new Error(message);
  }
  return response.json() as Promise<T>;
}

export const providerLabel = (health: Health | null) =>
  health ? ({openai: 'OpenAI', anthropic: 'Anthropic', deepseek: 'DeepSeek'})[health.provider] : 'AI';
