import { useState } from "react";

/** A version's feature video (#204): a minute of the highlights, from demo data, captions drawn in. No sound. */
export type FeatureVideoInfo = { version: string; url: string };

const OFF = "saw_whatsnew_video";

export function videosOff(): boolean {
  return localStorage.getItem(OFF) === "off";
}

export function FeatureVideo({ video, autoPlay = false }: { video: FeatureVideoInfo; autoPlay?: boolean }) {
  return (
    <video
      key={video.url}
      src={video.url}
      className="w-full rounded-lg border border-slate-200 bg-black dark:border-slate-700"
      aria-label={`What's new in ${video.version}: a short video of the highlights, with captions and no sound`}
      controls
      muted
      playsInline
      autoPlay={autoPlay}
      preload="metadata"
    />
  );
}

/** In What's new: the video, playing, unless videos are turned off, when it's one click away. */
export function WhatsNewVideo({ video }: { video: FeatureVideoInfo }) {
  const [off, setOff] = useState(videosOff());
  const [show, setShow] = useState(false);
  if (off && !show) {
    return (
      <button type="button" className="text-xs font-medium text-brand-700 hover:underline dark:text-brand-300" onClick={() => setShow(true)}>
        ▶ Watch what's new in {video.version}
      </button>
    );
  }
  return (
    <div className="space-y-1">
      <FeatureVideo video={video} autoPlay />
      {!off && (
        <button
          type="button"
          className="text-xs muted hover:underline"
          onClick={() => {
            localStorage.setItem(OFF, "off");
            setOff(true);
          }}
        >
          Don't play videos after updates
        </button>
      )}
      {off && (
        <button
          type="button"
          className="text-xs muted hover:underline"
          onClick={() => {
            localStorage.removeItem(OFF);
            setOff(false);
          }}
        >
          Play videos after updates again
        </button>
      )}
    </div>
  );
}
