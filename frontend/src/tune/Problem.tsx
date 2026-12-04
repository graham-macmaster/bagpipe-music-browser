import { useMutation, useQueryClient } from "@tanstack/react-query";

import { send } from "../api/client";
import type { TuneDetail } from "../api/types";
import { ConnectButton } from "../drive/ConnectButton";
import { useDrive } from "../drive/useDrive";

/** Whether `Problem` says why pages are not shown, so that each need not. */
export const explains = (tune: TuneDetail) =>
  tune.problem === "reconnect" ||
  tune.problem === "offline" ||
  (tune.problem === "missing" && tune.rebuildable);

function missingPages(tune: TuneDetail) {
  const numbers = tune.segments.flatMap((s, index) => (s.crop ? [] : [index + 1]));
  if (tune.segments.length === 1) return "This page is";
  return numbers.length === 1 ? `Page ${numbers[0]} is` : `Pages ${numbers.join(", ")} are`;
}

export function Problem({ tune, retry }: { tune: TuneDetail; retry: () => void }) {
  const queries = useQueryClient();
  const drive = useDrive().data;
  const rebuild = useMutation({
    mutationFn: () => send<TuneDetail>("POST", `/api/tunes/${tune.id}/rebuild`),
    onSuccess: (fixed) => queries.setQueryData(["tune", tune.id], fixed),
  });
  if (!explains(tune)) return null;
  return (
    <div className="problem">
      {tune.problem === "missing" && (
        <>
          <p role="alert">{missingPages(tune)} missing from Google Drive.</p>
          <button disabled={rebuild.isPending} onClick={() => rebuild.mutate()}>
            Rebuild
          </button>
          {rebuild.error && <p role="alert">{rebuild.error.message}</p>}
        </>
      )}
      {tune.problem === "reconnect" && (
        <>
          <p role="alert">Google Drive needs reconnecting.</p>
          {drive?.can_manage ? (
            <ConnectButton label="Reconnect" />
          ) : (
            <p>Reconnect it on the computer.</p>
          )}
        </>
      )}
      {tune.problem === "offline" && (
        <>
          <p role="alert">Cannot reach Google Drive.</p>
          <button onClick={retry}>Try again</button>
        </>
      )}
    </div>
  );
}
