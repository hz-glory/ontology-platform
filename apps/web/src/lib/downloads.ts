/**
 * Shared download links for CSV exports.
 *
 * Every download goes through the same ``/api/backend`` proxy so the bearer
 * token stays in the httpOnly cookie. Object exports, audit exports, and
 * import error reports all use this helper (P0-6).
 */

type DownloadParams = URLSearchParams | Record<string, string | string[] | undefined>;

export function backendDownloadHref(path: string, params?: DownloadParams): string {
  const normalized = path.startsWith("/") ? path : `/${path}`;
  const query =
    params instanceof URLSearchParams ? params : params ? toSearchParams(params) : null;
  const suffix = query && query.toString() ? `?${query.toString()}` : "";
  return `/api/backend${normalized}${suffix}`;
}

function toSearchParams(params: Record<string, string | string[] | undefined>): URLSearchParams {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined) {
      continue;
    }
    for (const item of Array.isArray(value) ? value : [value]) {
      query.append(key, item);
    }
  }
  return query;
}
