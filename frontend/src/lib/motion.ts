import gsap from "gsap";

export function isReducedMotion(): boolean {
  if (typeof window === "undefined") return false;
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

export function animatePageEntrance(target: HTMLElement | string): void {
  if (isReducedMotion() || typeof window === "undefined") return;

  gsap.fromTo(
    target,
    { opacity: 0, y: 16 },
    {
      opacity: 1,
      y: 0,
      duration: 0.45,
      ease: "power2.out",
      clearProps: "all",
    },
  );
}

export function animateStaggerCards(selector: string, parent?: HTMLElement): void {
  if (isReducedMotion() || typeof window === "undefined") return;

  const elements = parent ? parent.querySelectorAll(selector) : document.querySelectorAll(selector);
  if (!elements || elements.length === 0) return;

  gsap.fromTo(
    elements,
    { opacity: 0, y: 20 },
    {
      opacity: 1,
      y: 0,
      duration: 0.4,
      stagger: 0.06,
      ease: "power2.out",
      clearProps: "all",
    },
  );
}

export function animateModalEntrance(modalElement: HTMLElement): void {
  if (isReducedMotion() || typeof window === "undefined") return;

  gsap.fromTo(
    modalElement,
    { opacity: 0, scale: 0.94, y: 10 },
    {
      opacity: 1,
      scale: 1,
      y: 0,
      duration: 0.28,
      ease: "back.out(1.4)",
      clearProps: "all",
    },
  );
}
