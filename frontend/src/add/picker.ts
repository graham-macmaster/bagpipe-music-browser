/** Google's own file picker, loaded from Google only when it is wanted. */
import type { PickerSettings } from "../api/types";

const SCRIPT = "https://apis.google.com/js/api.js";
const TYPES = "application/pdf,image/jpeg,image/png,image/heic,image/heif";

interface Picked {
  action: string;
  docs?: { id: string }[];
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
        DocsView: new () => { setMimeTypes(types: string): unknown };
        Feature: { MULTISELECT_ENABLED: string };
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
  return new Promise((resolve) => {
    new api.PickerBuilder()
      .addView(new api.DocsView().setMimeTypes(TYPES))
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
