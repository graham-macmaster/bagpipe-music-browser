/** A stand-in for the API: answers fetch from a table of handlers. */
import { vi } from "vitest";

export type Handler = (url: URL, body: unknown) => Response | Promise<Response>;

export const json = (body: unknown, status = 200, headers: Record<string, string> = {}) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json", ...headers },
  });

export const empty = (status = 204) => new Response(null, { status });

export interface Call {
  method: string;
  url: URL;
  body: unknown;
}

/** Keys are "METHOD /path". Returns the calls made, in order. */
export function stubApi(handlers: Record<string, Handler>): Call[] {
  const calls: Call[] = [];
  vi.stubGlobal("fetch", async (input: string, init: RequestInit = {}) => {
    const url = new URL(input, "http://localhost");
    const method = init.method ?? "GET";
    const body: unknown = typeof init.body === "string" ? JSON.parse(init.body) : undefined;
    calls.push({ method, url, body });
    const handler = handlers[`${method} ${url.pathname}`];
    return handler ? handler(url, body) : json({ detail: "not stubbed" }, 404);
  });
  return calls;
}
