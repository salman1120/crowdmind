/** Shared button with a pending state and accessible label. */
import type { ReactNode } from "react";

/** Render an action button with its pending and disabled states. */
export function PendingButton({ pending, disabled, onClick, children, className = "button secondary" }: {
  pending: boolean;
  disabled?: boolean;
  onClick: () => void;
  children: ReactNode;
  className?: string;
}) {
  return (
    <button type="button" className={className} disabled={disabled}
      aria-disabled={pending} data-pending={pending}
      onClick={() => {
        if (!pending) onClick();
      }}>
      {children}
    </button>
  );
}
