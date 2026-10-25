export type ApiHealth = {
  status: "ok" | "error" | "unreachable";
  service?: string;
  version?: string;
  checks?: Record<string, string>;
  error?: string;
};

function apiBaseUrl(): string {
  return (
    process.env.API_INTERNAL_URL ??
    process.env.NEXT_PUBLIC_API_URL ??
    "http://localhost:8000"
  );
}

export async function fetchApiHealth(): Promise<ApiHealth> {
  try {
    const response = await fetch(`${apiBaseUrl()}/healthz`, {
      cache: "no-store",
      signal: AbortSignal.timeout(1500),
    });

    if (!response.ok) {
      return {
        status: "error",
        error: `API returned HTTP ${response.status}`,
      };
    }

    return (await response.json()) as ApiHealth;
  } catch (error) {
    return {
      status: "unreachable",
      error: error instanceof Error ? error.message : "API request failed",
    };
  }
}
