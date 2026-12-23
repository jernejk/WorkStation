import { useRef, useState } from "react";

/** A version's feature video (#204), with captions drawn into the demo footage. */
export type FeatureVideoInfo = { version: string; url: string };

const OFF = "saw_whatsnew_video";

export function videosOff(): boolean {
  return localStorage.getItem(OFF) === "off";
}

// Browsers expose different audio indicators. Older demos have no audio track.
function hasSound(player: HTMLVideoElement & {
  webkitAudioDecodedByteCount?: number;
  audioTracks?: { length: number };
  mozHasAudio?: boolean;
}) {
  return Boolean(player.webkitAudioDecodedByteCount || player.audioTracks?.length || player.mozHasAudio);
}

export function FeatureVideo({ video, startMuted = false }: { video: FeatureVideoInfo; startMuted?: boolean }) {
  const player = useRef<HTMLVideoElement>(null);
  const [offerSound, setOfferSound] = useState(false);

  function checkSound() {
    const el = player.current;
    setOfferSound(!!el && el.muted && hasSound(el));
  }

  function playWithSound() {
    const el = player.current;
    if (!el) return;
    el.currentTime = 0;
    el.muted = false;
    el.focus({ preventScroll: true });
    void el.play().catch(() => { /* The native play control is still available. */ });
  }

  return (
    <>
      <video
        key={video.url}
        ref={player}
        src={video.url}
        className="w-full rounded-lg border border-slate-200 bg-black dark:border-slate-700"
        aria-label={`What's new in ${video.version}, with captions`}
        controls
        muted={startMuted}
        playsInline
        autoPlay
        preload="metadata"
        onPlaying={checkSound}
        onVolumeChange={checkSound}
      />
      {offerSound && (
        <button type="button" className="text-xs font-medium text-brand-700 hover:underline dark:text-brand-300" onClick={playWithSound}>
          ▶ Play from the start with sound
        </button>
      )}
    </>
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
  // Leave room for the sound control below the 16:10 video on short laptop screens.
  return (
    <div className="mx-auto flex max-w-[90vh] flex-wrap items-center gap-x-4 gap-y-1">
      <FeatureVideo video={video} startMuted={!show} />
      {!off && (
        <button
          type="button"
          className="ml-auto text-xs muted hover:underline"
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
          className="ml-auto text-xs muted hover:underline"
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
