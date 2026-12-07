import type { Mode } from "../api/types";

const OPTIONS: { value: Mode; label: string; help: string }[] = [
  {
    value: "learning",
    label: "Learning",
    help: "Feedback after each card and hints on request",
  },
  {
    value: "grill",
    label: "Grill",
    help: "Strict interviewer. Feedback comes at the end",
  },
];

export function ModeToggle({
  mode,
  onChange,
  disabled,
}: {
  mode: Mode;
  onChange: (mode: Mode) => void;
  disabled?: boolean;
}) {
  return (
    <fieldset className="mode-toggle" disabled={disabled}>
      <legend className="sr-only">Mode</legend>
      {OPTIONS.map((option) => (
        <label
          key={option.value}
          className={`mode-option mode-${option.value}`}
        >
          <input
            type="radio"
            name="mode"
            value={option.value}
            checked={mode === option.value}
            onChange={() => onChange(option.value)}
            aria-describedby={`mode-help-${option.value}`}
          />
          <span>{option.label}</span>
          <span id={`mode-help-${option.value}`} className="sr-only">
            {option.help}
          </span>
        </label>
      ))}
    </fieldset>
  );
}
