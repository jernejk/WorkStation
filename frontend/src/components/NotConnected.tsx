import { Link } from "react-router-dom";
import { useDirectOutlook } from "../lib/outlook";

/** One line where direct sign-in leaves something out, so a page doesn't just look empty. Nothing with the Logic App. */
export default function NotConnected({ what, className = "", onLeave }: { what: string; className?: string; onLeave?: () => void }) {
  if (!useDirectOutlook()) return null;
  return (
    <p className={`text-sm muted ${className}`}>
      Not connected with direct sign-in: {what}.{" "}
      <Link to="/settings#connection" className="underline" onClick={onLeave}>
        Connection settings
      </Link>
    </p>
  );
}
