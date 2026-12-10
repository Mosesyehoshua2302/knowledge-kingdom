import { useEffect, useRef, type RefObject } from "react";

const FOCUSABLE =
  'button:not([disabled]), [href], input:not([disabled]), [tabindex]:not([tabindex="-1"])';

/**
 * Keeps Tab and Shift+Tab inside `box` while `active`, calls `onEscape` on Escape, moves focus
 * to `start` (or the first control) when it turns on, and gives focus back when it turns off.
 */
export function useFocusTrap(
  box: RefObject<HTMLElement | null>,
  active: boolean,
  onEscape: () => void,
  start?: RefObject<HTMLElement | null>,
) {
  const escape = useRef(onEscape);
  useEffect(() => {
    escape.current = onEscape;
  }, [onEscape]);

  useEffect(() => {
    if (!active) return;
    const before = document.activeElement as HTMLElement | null;
    const items = () =>
      box.current ? Array.from(box.current.querySelectorAll<HTMLElement>(FOCUSABLE)) : [];
    (start?.current ?? items()[0])?.focus();
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        escape.current();
        return;
      }
      if (e.key !== "Tab" || !box.current) return;
      const list = items();
      const first = list[0];
      const last = list[list.length - 1];
      if (!first || !last) return;
      const inside = box.current.contains(document.activeElement);
      if (e.shiftKey && (document.activeElement === first || !inside)) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && (document.activeElement === last || !inside)) {
        e.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", onKeyDown, true);
    return () => {
      document.removeEventListener("keydown", onKeyDown, true);
      if (before?.isConnected) before.focus();
    };
  }, [active, box, start]);
}
