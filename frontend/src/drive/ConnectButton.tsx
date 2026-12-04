import { useMutation } from "@tanstack/react-query";

import { send } from "../api/client";
import { leaveFor } from "./leave";

export function ConnectButton({ label }: { label: string }) {
  const connect = useMutation({
    mutationFn: () => send<{ url: string }>("POST", "/api/drive/connect"),
    onSuccess: ({ url }) => leaveFor(url),
  });
  return (
    <>
      <button disabled={connect.isPending} onClick={() => connect.mutate()}>
        {label}
      </button>
      {connect.error && <p role="alert">{connect.error.message}</p>}
    </>
  );
}
