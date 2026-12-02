import { useEffect } from "react";
import { useLocation } from "react-router-dom";
import { api } from "../api/client";

/** For the anonymous daily usage summary (Settings → Privacy): tells WorkStation which page was opened, and each
 * minute its window is in front of you. Only this PC's WorkStation hears it; it keeps counts only while the summary
 * is on, and only the page's name (a topic's page is "topic", whichever topic). */
export function useUsage() {
  const { pathname } = useLocation();
  useEffect(() => {
    api.post("/api/usage", { path: pathname }).catch(() => {});
  }, [pathname]);
  useEffect(() => {
    const t = window.setInterval(() => {
      if (document.visibilityState === "visible") api.post("/api/usage", { minute: true }).catch(() => {});
    }, 60_000);
    return () => window.clearInterval(t);
  }, []);
}
