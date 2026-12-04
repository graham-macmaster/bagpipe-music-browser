/** Google's own file picker, loaded from Google only when it is wanted. */
import type { PickerSettings } from "../api/types";

const SCRIPT = "https://apis.google.com/js/api.js";
const TYPES = "application/pdf,image/jpeg,image/png,image/heic,image/heif";

interface Picked {
  action: string;
  docs?: { id: string }[];
}

interface DocsView {
  setMimeTypes(types: string): DocsView;
  setIncludeFolders(included: boolean): DocsView;
  setParent(id: string): DocsView;
  setMode(mode: string): DocsView;
  setOwnedByMe(mine: boolean): DocsView;
  setEnableDrives(enabled: boolean): DocsView;
}

interface Builder {
  addView(view: unknown): Builder;
  enableFeature(feature: string): Builder;
  setOAuthToken(token: string): Builder;
  setDeveloperKey(key: string): Builder;
  setAppId(id: string): Builder;
  setOrigin(origin: string): Builder;
  setCallback(callback: (data: Picked) => void): Builder;
  build(): { setVisible(visible: boolean): void };
}

declare global {
  interface Window {
    gapi?: { load(name: string, done: () => void): void };
    google?: {
      picker: {
        PickerBuilder: new () => Builder;
        DocsView: new () => DocsView;
        DocsViewMode: { LIST: string };
        Feature: { MULTISELECT_ENABLED: string; SUPPORT_DRIVES: string };
      };
    };
  }
}

function loadScript(): Promise<void> {
  if (window.gapi) return Promise.resolve();
  return new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = SCRIPT;
    script.onload = () => resolve();
    script.onerror = () => {
      script.remove();
      reject(new Error("Could not load the picker from Google. Is something blocking it?"));
    };
    document.head.append(script);
  });
}

/** The chosen files' ids; none if the picker is closed. */
export async function pickFiles(settings: PickerSettings): Promise<string[]> {
  await loadScript();
  await new Promise<void>((resolve) => window.gapi!.load("picker", resolve));
  const api = window.google!.picker;
  // A list, since the app may not see thumbnails of files not yet picked.
  const files = () => new api.DocsView().setMimeTypes(TYPES).setMode(api.DocsViewMode.LIST);
  const folders = () => files().setIncludeFolders(true);
  return new Promise((resolve) => {
    new api.PickerBuilder()
      // My Drive, what others share, shared drives, then everything at once.
      .addView(
        new api.DocsView()
          .setMimeTypes(TYPES)
          .setIncludeFolders(true)
          .setParent("root")
          .setMode(api.DocsViewMode.LIST),
      )
      .addView(folders().setOwnedByMe(false))
      .addView(folders().setEnableDrives(true))
      .addView(files())
      .enableFeature(api.Feature.SUPPORT_DRIVES)
      .enableFeature(api.Feature.MULTISELECT_ENABLED)
      .setOAuthToken(settings.token)
      .setDeveloperKey(settings.api_key)
      .setAppId(settings.app_id)
      .setOrigin(window.location.origin)
      .setCallback((data) => {
        if (data.action === "picked") resolve((data.docs ?? []).map((doc) => doc.id));
        else if (data.action === "cancel") resolve([]);
      })
      .build()
      .setVisible(true);
  });
}
