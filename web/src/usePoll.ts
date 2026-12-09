import { useEffect, useRef } from "react";

export const POLL_MS = 5000;

/**
 * Runs `fn` once on mount, then every `intervalMs` while the page is visible.
 * Hidden pages (phone locked, app in background) stop polling; when the page
 * becomes visible again it refreshes at once and resumes.
 */
export function usePoll(fn: () => unknown, intervalMs: number = POLL_MS): void {
  const fnRef = useRef(fn);
  fnRef.current = fn;

  useEffect(() => {
    let timer: number | undefined;
    const tick = () => {
      void fnRef.current();
    };
    const start = () => {
      if (timer === undefined) timer = window.setInterval(tick, intervalMs);
    };
    const stop = () => {
      if (timer !== undefined) {
        window.clearInterval(timer);
        timer = undefined;
      }
    };
    const onVisibility = () => {
      if (document.visibilityState === "visible") {
        tick();
        start();
      } else {
        stop();
      }
    };

    tick();
    if (document.visibilityState === "visible") start();
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      stop();
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [intervalMs]);
}
