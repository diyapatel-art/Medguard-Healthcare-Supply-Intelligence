import { useId, useState } from 'react';

/**
 * Accessible toggletip ("?" trigger) explaining technical healthcare logistics concepts
 * on click/Enter/Space or Esc dismissal without cluttering the interface.
 */
export function Toggletip({ label, text }: { label: string; text: string }) {
  const [open, setOpen] = useState(false);
  const id = useId();

  return (
    <span className="toggletip-wrap">
      <button
        type="button"
        className="toggletip-btn"
        aria-label={`Explain ${label}`}
        aria-expanded={open}
        aria-controls={id}
        onClick={() => setOpen((v) => !v)}
        onBlur={(e) => {
          if (!e.currentTarget.parentElement?.contains(e.relatedTarget as Node)) {
            setOpen(false);
          }
        }}
        onKeyDown={(e) => {
          if (e.key === 'Escape') setOpen(false);
        }}
      >
        ?
      </button>
      {open && (
        <span id={id} role="tooltip" className="toggletip-bubble">
          {text}
        </span>
      )}
    </span>
  );
}
