import { useMutation, useQueryClient } from "@tanstack/react-query";

import { send } from "../api/client";
import { ConnectButton } from "./ConnectButton";
import { useDrive } from "./useDrive";

export function DriveStatus({ failed, add }: { failed: boolean; add: () => void }) {
  const queries = useQueryClient();
  const { data } = useDrive();
  const disconnect = useMutation({
    mutationFn: () => send("DELETE", "/api/drive"),
    onSuccess: () => queries.invalidateQueries(),
  });
  if (!data?.configured) return null;
  const ask = () => {
    if (window.confirm("Disconnect Google Drive? Your files stay there.")) disconnect.mutate();
  };
  return (
    <footer className="drive" data-pinned={!data.connected || data.can_manage}>
      {failed && !data.connected && <p role="alert">Could not connect Google Drive. Try again.</p>}
      {data.connected ? (
        <>
          <p>Google Drive connected</p>
          <div className="drive-actions">
            <button onClick={add}>{data.can_manage ? "Add music" : "Added files"}</button>
            {data.can_manage && <button onClick={ask}>Disconnect</button>}
          </div>
        </>
      ) : data.can_manage ? (
        <ConnectButton label="Connect Google Drive" />
      ) : (
        <p>Connect Google Drive on the computer.</p>
      )}
      {disconnect.error && <p role="alert">{disconnect.error.message}</p>}
    </footer>
  );
}
