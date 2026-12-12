export class ApiError extends Error {
  constructor(public userMessage: string, public detail: unknown, public code = "REQUEST_FAILED", public recoverable = false, public pipeline?: Item[]) {
    super(userMessage);
  }
}

export async function safeFetchJson(path: string, options: RequestInit) {
  let response: Response;
  let data;
  try {
    response = await fetch(path, options);
    data = JSON.parse(await response.text());
  } catch {
    throw new ApiError("网络响应中断，研究任务可能已在后台受理。请点击下方按钮重新同步，无需重复提交。", null, "RESPONSE_INTERRUPTED", true);
  }
  if (!response.ok) {
    const message = data?.message || (typeof data?.detail === "string" ? data.detail : "请检查标记的字段后重试");
    throw new ApiError(message, data?.field_errors || data?.detail, data?.code, false, data?.pipeline);
  }
  return data;
}

export function api(path: string, body?: unknown, method?: string) {
  const headers: Record<string, string> = {"Content-Type": "application/json"};
  if (body && typeof body === "object" && "client_request_id" in body) {
    headers["Idempotency-Key"] = String(body.client_request_id);
  }
  return safeFetchJson("/api/v1" + path, {
    method: method ?? (body ? "POST" : "GET"), headers,
    body: body ? JSON.stringify(body) : undefined,
  });
}

export type Item = Record<string, any>;
export function openRun(run:Item){window.dispatchEvent(new CustomEvent('quant-run',{detail:run}));}
