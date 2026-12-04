import { afterEach, expect, it, vi } from "vitest";

import { pickFiles } from "./picker";

afterEach(() => {
  delete window.gapi;
  delete window.google;
});

it("offers My Drive by folder, shared items, shared drives and everything", async () => {
  const views: string[][] = [];
  class DocsView {
    calls: string[] = [];
    setMimeTypes = () => this;
    setIncludeFolders = (on: boolean) => (this.calls.push(`folders:${on}`), this);
    setParent = (id: string) => (this.calls.push(`parent:${id}`), this);
    setMode = (mode: string) => (this.calls.push(`mode:${mode}`), this);
    setOwnedByMe = (mine: boolean) => (this.calls.push(`mine:${mine}`), this);
    setEnableDrives = (on: boolean) => (this.calls.push(`drives:${on}`), this);
  }
  const features: unknown[] = [];
  let done: (data: { action: string }) => void = () => undefined;
  const builder: Record<string, unknown> = new Proxy(
    {},
    {
      get: (_, name) => (value: unknown) => {
        if (name === "addView") views.push((value as DocsView).calls);
        if (name === "enableFeature") features.push(value);
        if (name === "setCallback") done = value as typeof done;
        if (name === "build") return { setVisible: () => done({ action: "cancel" }) };
        return builder;
      },
    },
  );
  window.gapi = { load: (_, ready) => ready() };
  window.google = {
    picker: {
      PickerBuilder: vi.fn(function () {
        return builder;
      }) as never,
      DocsView,
      DocsViewMode: { LIST: "list" },
      Feature: { MULTISELECT_ENABLED: "multi", SUPPORT_DRIVES: "drives" },
    },
  };
  await expect(pickFiles({ token: "t", api_key: "k", app_id: "1" })).resolves.toEqual([]);
  expect(views).toEqual([
    ["folders:true", "parent:root", "mode:list"],
    ["mode:list", "folders:true", "mine:false"],
    ["mode:list", "folders:true", "drives:true"],
    ["mode:list"],
  ]);
  expect(features).toEqual(["drives", "multi"]);
});
