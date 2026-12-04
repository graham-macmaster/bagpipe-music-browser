import { afterEach, expect, it, vi } from "vitest";

import { pickFiles } from "./picker";

afterEach(() => {
  delete window.gapi;
  delete window.google;
});

it("opens on My Drive's folders, with a list of everything beside it", async () => {
  const views: string[][] = [];
  class DocsView {
    calls: string[] = [];
    setMimeTypes = () => this;
    setIncludeFolders = (on: boolean) => (this.calls.push(`folders:${on}`), this);
    setParent = (id: string) => (this.calls.push(`parent:${id}`), this);
    setMode = (mode: string) => (this.calls.push(`mode:${mode}`), this);
  }
  let done: (data: { action: string }) => void = () => undefined;
  const builder: Record<string, unknown> = new Proxy(
    {},
    {
      get: (_, name) => (value: unknown) => {
        if (name === "addView") views.push((value as DocsView).calls);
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
      Feature: { MULTISELECT_ENABLED: "multi" },
    },
  };
  await expect(pickFiles({ token: "t", api_key: "k", app_id: "1" })).resolves.toEqual([]);
  expect(views).toEqual([["folders:true", "parent:root", "mode:list"], ["mode:list"]]);
});
