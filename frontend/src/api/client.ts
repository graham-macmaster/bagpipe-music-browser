export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number, // 0 when the server could not be reached
    readonly retryAfter?: number,
  ) {
    super(message);
  }
}

let unauthorized: () => void = () => undefined;

/** Called when a request finds that the session has ended. */
export function onUnauthorized(handler: () => void): void {
  unauthorized = handler;
}

async function request(method: string, path: string, body?: unknown): Promise<unknown> {
  let response: Response;
  try {
    response = await fetch(path, {
      method,
      headers: body === undefined ? undefined : { "content-type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError("Cannot reach the library", 0);
  }
  if (response.ok) {
    return response.status === 204 ? undefined : response.json();
  }
  if (response.status === 401 && path !== "/api/session") unauthorized();
  const detail = await response
    .json()
    .then((data: { detail?: unknown }) => data.detail)
    .catch(() => undefined);
  const wait = Number(response.headers.get("Retry-After"));
  throw new ApiError(
    typeof detail === "string" ? detail : `The library answered ${response.status}`,
    response.status,
    wait > 0 ? wait : undefined,
  );
}

export const getJson = <T>(path: string) => request("GET", path) as Promise<T>;

export const send = <T = void>(method: string, path: string, body?: unknown) =>
  request(method, path, body) as Promise<T>;
