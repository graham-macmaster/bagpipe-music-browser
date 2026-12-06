import { useQueryClient } from "@tanstack/react-query";
import { type FormEvent, type ReactNode, useCallback, useEffect, useState } from "react";

import { ApiError, getJson, onUnauthorized, send } from "../api/client";
import { useZoomed } from "../tune/gestures";

type Status = "checking" | "unreachable" | "locked" | "open";

export function PasscodeGate({ children }: { children: ReactNode }) {
  const zoomed = useZoomed();
  const [status, setStatus] = useState<Status>("checking");
  // Once shown, the app stays mounted so that nothing typed is lost.
  const [shown, setShown] = useState(false);
  const queries = useQueryClient();

  const open = useCallback(() => {
    setShown(true);
    setStatus("open");
  }, []);

  const check = useCallback(() => {
    getJson<{ signed_in: boolean }>("/api/session").then(
      (state) => (state.signed_in ? open() : setStatus("locked")),
      () => setStatus("unreachable"),
    );
  }, [open]);

  useEffect(() => {
    onUnauthorized(() => setStatus("locked"));
    check();
  }, [check]);

  return (
    <>
      {shown && (
        <div className="app" data-zoomed={zoomed} inert={status !== "open"}>
          {children}
        </div>
      )}
      {status === "unreachable" && (
        <div className="gate">
          <p role="alert">Cannot reach the library. Is the computer awake?</p>
          <button onClick={check}>Try again</button>
        </div>
      )}
      {status === "locked" && (
        <PasscodeForm
          onSignedIn={() => {
            open();
            void queries.invalidateQueries();
          }}
        />
      )}
    </>
  );
}

function explain(error: unknown): string {
  if (!(error instanceof ApiError)) return "Something went wrong.";
  if (error.status === 401) return "Wrong passcode";
  if (error.status === 429) return `Too many tries. Wait ${error.retryAfter ?? 30} seconds.`;
  return error.message;
}

function PasscodeForm({ onSignedIn }: { onSignedIn: () => void }) {
  const [passcode, setPasscode] = useState("");
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setProblem("");
    try {
      await send("POST", "/api/session", { passcode });
      onSignedIn();
    } catch (error) {
      setProblem(explain(error));
      setBusy(false);
    }
  }

  return (
    <div className="gate" role="dialog" aria-modal="true" aria-label="Sign in">
      <form onSubmit={(event) => void submit(event)}>
        <label>
          Passcode
          <input
            type="password"
            autoComplete="current-password"
            autoFocus
            required
            maxLength={200}
            value={passcode}
            onChange={(event) => setPasscode(event.target.value)}
          />
        </label>
        <button type="submit" disabled={busy}>
          Open the library
        </button>
        {problem && <p role="alert">{problem}</p>}
      </form>
    </div>
  );
}
