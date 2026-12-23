import { useEffect } from "react";
import { Failed } from "../api/client";
import { useToast } from "../components/Toast";

/**
 * A failed change never goes unnoticed. Most pages say so where it happened. This covers the rest: it says why, and
 * reads the lists again, because a change can go through even when the answer to it gets lost.
 */
export function useFailedChanges(reload: () => void) {
  const notify = useToast();
  useEffect(() => {
    const failed = ({ reason }: PromiseRejectionEvent) => {
      if (!(reason instanceof Failed && reason.change)) return;
      notify(reason.message, { kind: "error" });
      reload();
    };
    window.addEventListener("unhandledrejection", failed);
    return () => window.removeEventListener("unhandledrejection", failed);
  }, [notify, reload]);
}
