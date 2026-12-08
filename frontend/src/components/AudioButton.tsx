import { useEffect, useRef, useState } from "react";

interface Props {
  url: string | null | undefined;
  label: string;
  /** Called when the browser cannot play the file, for example when the link has expired. */
  onFailed?: () => void;
}

export function AudioButton({ url, label, onFailed }: Props) {
  const audio = useRef<HTMLAudioElement | null>(null);
  const [playing, setPlaying] = useState(false);
  const [problem, setProblem] = useState(false);

  useEffect(() => () => audio.current?.pause(), []);

  if (!url) {
    return (
      <div>
        <button type="button" disabled aria-describedby="audio-missing">
          {label}
        </button>
        <p id="audio-missing" className="muted">
          Audio is not available for this card. Read the question below.
        </p>
      </div>
    );
  }

  async function toggle() {
    // A refetch hands out a fresh presigned link. Use it next time the user presses play.
    if (audio.current && audio.current.paused && audio.current.src !== url) audio.current = null;
    if (!audio.current) {
      const el = new Audio(url as string);
      el.onended = () => setPlaying(false);
      el.onpause = () => setPlaying(false);
      el.onplay = () => setPlaying(true);
      el.onerror = () => {
        setPlaying(false);
        setProblem(true);
        onFailed?.();
      };
      audio.current = el;
    }
    const el = audio.current;
    if (el.paused) {
      try {
        setProblem(false);
        await el.play();
      } catch {
        setProblem(true);
        onFailed?.();
      }
    } else {
      el.pause();
    }
  }

  return (
    <div>
      <button type="button" onClick={() => void toggle()} aria-pressed={playing}>
        {playing ? "Pause audio" : label}
      </button>
      {problem ? (
        <p role="status" className="muted">
          The audio could not play. Read the question below.
        </p>
      ) : null}
    </div>
  );
}
