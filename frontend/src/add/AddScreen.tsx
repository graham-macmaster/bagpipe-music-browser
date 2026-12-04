import { useMutation } from "@tanstack/react-query";
import { useState } from "react";

import { getJson, send } from "../api/client";
import type { Inspection, PickerSettings } from "../api/types";
import { useDrive } from "../drive/useDrive";
import { ChooseAgain } from "../review/ChooseAgain";
import { Confirm } from "./Confirm";
import { Jobs } from "./Jobs";
import { pickFiles } from "./picker";
import { useJobs } from "./useJobs";

export function AddScreen({ back }: { back: () => void }) {
  const { data: drive } = useDrive();
  const jobs = useJobs();
  const [found, setFound] = useState<Inspection>();
  const choose = useMutation({
    mutationFn: async () => {
      const ids = await pickFiles(await getJson<PickerSettings>("/api/drive/picker"));
      if (ids.length === 0) return undefined;
      return send<Inspection>("POST", "/api/adds/inspect", { file_ids: ids });
    },
    onSuccess: setFound,
  });
  return (
    <div className="add">
      <button className="back" onClick={back}>
        Back to results
      </button>
      <h1>Add music</h1>
      {drive &&
        (!drive.can_manage ? (
          <p>Add music on the computer.</p>
        ) : !drive.connected ? (
          <p>Connect Google Drive first, at the foot of the list.</p>
        ) : found ? (
          <Confirm found={found} close={() => setFound(undefined)} />
        ) : (
          <button className="primary" disabled={choose.isPending} onClick={() => choose.mutate()}>
            Choose from Google Drive
          </button>
        ))}
      {choose.isPending && <p role="status">Waiting for your files...</p>}
      {choose.error && <p role="alert">{choose.error.message}</p>}
      {jobs.error && <p role="alert">{jobs.error.message}</p>}
      <Jobs jobs={jobs.data ?? []} canManage={drive?.can_manage ?? false} />
      {drive?.connected && drive.can_manage && <ChooseAgain />}
    </div>
  );
}
