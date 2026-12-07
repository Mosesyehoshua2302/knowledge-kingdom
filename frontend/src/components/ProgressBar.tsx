export function ProgressBar({
  done,
  total,
  label,
}: {
  done: number;
  total: number;
  label: string;
}) {
  const shown = Math.min(done, total);
  return (
    <div className="progress">
      <div
        role="progressbar"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={total}
        aria-valuenow={shown}
        aria-valuetext={`${shown} of ${total} cards done`}
        className="progress-track"
      >
        <div
          className="progress-fill"
          style={{ transform: `scaleX(${total ? shown / total : 0})` }}
        />
      </div>
      <p className="progress-text">
        {shown} of {total} cards done
      </p>
    </div>
  );
}
