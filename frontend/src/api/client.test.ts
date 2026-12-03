import { describe, expect, it, vi } from "vitest";

import { empty, json, stubApi } from "../test/server";
import { ApiError, getJson, onUnauthorized, send } from "./client";

describe("client", () => {
  it("returns the body, or nothing for 204", async () => {
    stubApi({ "GET /api/books": () => json([1]), "DELETE /api/session": () => empty() });
    await expect(getJson("/api/books")).resolves.toEqual([1]);
    await expect(send("DELETE", "/api/session")).resolves.toBeUndefined();
  });

  it("turns a failed fetch into ApiError status 0", async () => {
    vi.stubGlobal("fetch", () => Promise.reject(new TypeError("offline")));
    await expect(getJson("/api/books")).rejects.toMatchObject({
      status: 0,
      message: "Cannot reach the library",
    });
  });

  it("carries the reason and the wait", async () => {
    stubApi({
      "POST /api/session": () => json({ detail: "too many" }, 429, { "Retry-After": "30" }),
    });
    const error = await send("POST", "/api/session", {}).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 429, message: "too many", retryAfter: 30 });
  });

  it("reports an ended session, but not a wrong passcode", async () => {
    const ended = vi.fn();
    onUnauthorized(ended);
    stubApi({
      "GET /api/books": () => json({ detail: "x" }, 401),
      "POST /api/session": () => json({ detail: "wrong" }, 401),
    });
    await expect(send("POST", "/api/session", {})).rejects.toThrow("wrong");
    expect(ended).not.toHaveBeenCalled();
    await expect(getJson("/api/books")).rejects.toThrow();
    expect(ended).toHaveBeenCalledOnce();
  });
});
