import { Monitor, Moon, Sun, type LucideIcon } from "lucide-react";
import { useState } from "react";
import {
  applyPreference,
  readPreference,
  savePreference,
  type ThemePreference,
} from "../lib/theme";

const OPTIONS: { value: ThemePreference; label: string; icon: LucideIcon }[] = [
  { value: "light", label: "Light theme", icon: Sun },
  { value: "dark", label: "Dark theme", icon: Moon },
  { value: "system", label: "Match system theme", icon: Monitor },
];

/** Light / dark / system. The choice applies at once and is remembered when storage allows. */
export function ThemeSwitch() {
  const [preference, setPreference] = useState<ThemePreference>(() => readPreference());

  function choose(next: ThemePreference) {
    savePreference(next);
    applyPreference(next);
    setPreference(next);
  }

  return (
    <div
      role="group"
      aria-label="Theme"
      className="inline-flex overflow-hidden rounded-control border border-line bg-surface"
    >
      {OPTIONS.map(({ value, label, icon: Icon }) => (
        <button
          key={value}
          type="button"
          aria-label={label}
          aria-pressed={preference === value}
          onClick={() => {
            choose(value);
          }}
          className={`grid size-8 cursor-pointer place-items-center ${
            preference === value ? "bg-ink text-bg" : "text-muted hover:text-ink"
          }`}
        >
          <Icon size={15} aria-hidden="true" />
        </button>
      ))}
    </div>
  );
}
