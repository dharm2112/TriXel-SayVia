import gsap from "gsap";

export function isReducedMotion(): boolean {
  if (typeof window === "undefined") return false;
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** Crisp, GPU-composited container entrance using exponential ease-out. */
export function animatePageEntrance(target: HTMLElement | string): void {
  if (isReducedMotion() || typeof window === "undefined") return;

  gsap.fromTo(
    target,
    { opacity: 0, y: 10 },
    {
      opacity: 1,
      y: 0,
      duration: 0.26,
      ease: "expo.out",
      clearProps: "transform,opacity",
    },
  );
}

/**
 * Non-blocking choreographed stagger capped to the first 5 cards so users
 * never wait through long cascades (total cascade < 200ms).
 */
export function animateStaggerCards(selector: string, parent?: HTMLElement): void {
  if (isReducedMotion() || typeof window === "undefined") return;

  const elements = parent ? parent.querySelectorAll(selector) : document.querySelectorAll(selector);
  if (!elements || elements.length === 0) return;

  const capped = Array.from(elements).slice(0, 5);
  gsap.fromTo(
    capped,
    { opacity: 0, y: 12 },
    {
      opacity: 1,
      y: 0,
      duration: 0.24,
      stagger: 0.035,
      ease: "expo.out",
      clearProps: "transform,opacity",
    },
  );
}

/** Button-triggered dialog entrance: scales from 0.96 (never 0) with zero bounce. */
export function animateModalEntrance(modalElement: HTMLElement): void {
  if (isReducedMotion() || typeof window === "undefined") return;

  gsap.fromTo(
    modalElement,
    { opacity: 0, scale: 0.96, y: 6 },
    {
      opacity: 1,
      scale: 1,
      y: 0,
      duration: 0.2,
      ease: "power3.out",
      clearProps: "transform,opacity",
    },
  );
}
