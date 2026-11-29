"use client";

import { type KeyboardEvent, useEffect, useRef, useState } from "react";
import * as THREE from "three";

export type AssistantVisualState = "idle" | "listening" | "processing" | "speaking" | "error";

interface VoiceSphere3DProps {
  state: AssistantVisualState;
  size?: number;
  className?: string;
  onClick?: () => void;
  ariaLabel?: string;
  ariaPressed?: boolean;
}

/** Triggers voice sphere click action on Enter or Space without scrolling the page. */
export function handleVoiceSphereKeyDown(
  event: Pick<KeyboardEvent<HTMLElement>, "key" | "preventDefault">,
  onClick?: () => void,
): void {
  if (event.key === "Enter" || event.key === " ") {
    event.preventDefault();
    onClick?.();
  }
}

export function VoiceSphere3D({
  state,
  size = 280,
  className = "",
  onClick,
  ariaLabel,
  ariaPressed,
}: VoiceSphere3DProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [webglSupported, setWebglSupported] = useState(true);
  const [reducedMotion, setReducedMotion] = useState(() => {
    if (typeof window !== "undefined") {
      return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    }
    return false;
  });

  // Check reduced motion listener
  useEffect(() => {
    if (typeof window === "undefined") return;
    const mediaQuery = window.matchMedia("(prefers-reduced-motion: reduce)");
    const listener = (e: MediaQueryListEvent) => setReducedMotion(e.matches);
    mediaQuery.addEventListener("change", listener);
    return () => mediaQuery.removeEventListener("change", listener);
  }, []);

  useEffect(() => {
    const container = containerRef.current;
    if (!container || reducedMotion) return;

    let renderer: THREE.WebGLRenderer | null = null;
    let scene: THREE.Scene | null = null;
    let camera: THREE.PerspectiveCamera | null = null;
    let animationFrameId: number;

    try {
      scene = new THREE.Scene();
      camera = new THREE.PerspectiveCamera(45, 1, 0.1, 100);
      camera.position.z = 4.2;

      renderer = new THREE.WebGLRenderer({
        alpha: true,
        antialias: true,
        powerPreference: "high-performance",
      });
      renderer.setSize(size, size);
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
      container.appendChild(renderer.domElement);

      // Sphere Geometry: High subdivision for smooth noise deformation
      const geometry = new THREE.IcosahedronGeometry(1.2, 16);
      const originalPositions = geometry.attributes.position.clone();

      // Palette Colors based on State
      const stateColors = {
        idle: { primary: 0x0f766e, secondary: 0x14b8a6, glow: 0x2dd4bf },
        listening: { primary: 0x059669, secondary: 0x34d399, glow: 0x10b981 },
        processing: { primary: 0x0284c7, secondary: 0x38bdf8, glow: 0x60a5fa },
        speaking: { primary: 0x0d9488, secondary: 0x5eead4, glow: 0x2dd4bf },
        error: { primary: 0xdc2626, secondary: 0xf87171, glow: 0xfca5a5 },
      };

      const material = new THREE.MeshPhysicalMaterial({
        color: stateColors[state].primary,
        emissive: stateColors[state].secondary,
        emissiveIntensity: 0.35,
        roughness: 0.25,
        metalness: 0.1,
        clearcoat: 0.8,
        clearcoatRoughness: 0.15,
        wireframe: false,
        transparent: true,
        opacity: 0.94,
      });

      const sphere = new THREE.Mesh(geometry, material);
      scene.add(sphere);

      // Particle Aura Ring
      const particleCount = 72;
      const particleGeo = new THREE.BufferGeometry();
      const particlePos = new Float32Array(particleCount * 3);
      for (let i = 0; i < particleCount; i++) {
        const theta = (i / particleCount) * Math.PI * 2;
        const radius = 1.75 + Math.sin(i * 4) * 0.15;
        particlePos[i * 3] = Math.cos(theta) * radius;
        particlePos[i * 3 + 1] = Math.sin(theta) * radius;
        particlePos[i * 3 + 2] = (Math.random() - 0.5) * 0.4;
      }
      particleGeo.setAttribute("position", new THREE.BufferAttribute(particlePos, 3));
      const particleMat = new THREE.PointsMaterial({
        color: stateColors[state].glow,
        size: 0.05,
        transparent: true,
        opacity: 0.6,
        blending: THREE.AdditiveBlending,
      });
      const particles = new THREE.Points(particleGeo, particleMat);
      scene.add(particles);

      // Studio Lighting
      const ambientLight = new THREE.AmbientLight(0xffffff, 0.9);
      scene.add(ambientLight);

      const keyLight = new THREE.DirectionalLight(0xffffff, 1.4);
      keyLight.position.set(3, 4, 3);
      scene.add(keyLight);

      const fillLight = new THREE.PointLight(stateColors[state].glow, 2, 10);
      fillLight.position.set(-3, -2, 2);
      scene.add(fillLight);

      const clock = new THREE.Clock();

      const animate = () => {
        animationFrameId = requestAnimationFrame(animate);
        const elapsedTime = clock.getElapsedTime();

        // Speed & Intensity parameters per state
        let speed = 1.0;
        let waveIntensity = 0.08;

        if (state === "listening") {
          speed = 2.4;
          waveIntensity = 0.22;
        } else if (state === "processing") {
          speed = 3.0;
          waveIntensity = 0.14;
        } else if (state === "speaking") {
          speed = 2.0;
          waveIntensity = 0.18;
        } else if (state === "error") {
          speed = 1.2;
          waveIntensity = 0.05;
        }

        // Deform vertices with harmonic undulating waves
        const pos = geometry.attributes.position;
        const orig = originalPositions;
        for (let i = 0; i < pos.count; i++) {
          const ox = orig.getX(i);
          const oy = orig.getY(i);
          const oz = orig.getZ(i);

          const wave =
            Math.sin(ox * 2.5 + elapsedTime * speed) *
            Math.cos(oy * 2.5 + elapsedTime * speed * 0.8) *
            Math.sin(oz * 2.5 + elapsedTime * speed * 0.6);

          const scale = 1 + wave * waveIntensity;
          pos.setXYZ(i, ox * scale, oy * scale, oz * scale);
        }
        pos.needsUpdate = true;

        // Smooth rotation
        sphere.rotation.y = elapsedTime * 0.25;
        sphere.rotation.x = Math.sin(elapsedTime * 0.15) * 0.15;

        // Particle halo rotation
        particles.rotation.z = -elapsedTime * 0.18;
        particles.rotation.x = Math.cos(elapsedTime * 0.12) * 0.2;

        renderer?.render(scene!, camera!);
      };

      animate();
    } catch {
      // Catch WebGL context initialization issues
      setTimeout(() => setWebglSupported(false), 0);
    }

    return () => {
      cancelAnimationFrame(animationFrameId);
      if (renderer && renderer.domElement && container) {
        if (container.contains(renderer.domElement)) {
          container.removeChild(renderer.domElement);
        }
        renderer.dispose();
      }
    };
  }, [state, size, reducedMotion]);

  const accessibleName = ariaLabel ?? `Voice Assistant Status: ${state}`;

  // Graceful CSS/SVG Fallback if WebGL unavailable or user prefers reduced motion
  if (!webglSupported || reducedMotion) {
    const pulseColors: Record<AssistantVisualState, string> = {
      idle: "bg-teal-600 shadow-teal-500/30",
      listening: reducedMotion
        ? "bg-emerald-500 shadow-emerald-500/50"
        : "bg-emerald-500 shadow-emerald-500/50 animate-pulse",
      processing: reducedMotion
        ? "bg-sky-500 shadow-sky-500/40"
        : "bg-sky-500 shadow-sky-500/40 animate-spin",
      speaking: "bg-teal-500 shadow-teal-400/50",
      error: "bg-rose-500 shadow-rose-500/40",
    };

    return (
      <div
        className={`voice-sphere-fallback relative flex items-center justify-center cursor-pointer rounded-full focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-teal-300 ${className}`}
        style={{ width: size, height: size }}
        onClick={onClick}
        onKeyDown={(e) => handleVoiceSphereKeyDown(e, onClick)}
        role="button"
        tabIndex={0}
        aria-label={accessibleName}
        aria-pressed={ariaPressed}
      >
        <div
          className={`w-36 h-36 rounded-full transition-all duration-500 shadow-2xl flex items-center justify-center ${pulseColors[state]}`}
        >
          <div className="w-24 h-24 rounded-full bg-white/20 backdrop-blur-md border border-white/40 flex items-center justify-center">
            <svg
              className="w-10 h-10 text-white"
              fill="none"
              viewBox="0 0 24 24"
              stroke="currentColor"
              aria-hidden="true"
            >
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                strokeWidth={2}
                d="M19 11a7 7 0 01-7 7m0 0a7 7 0 01-7-7m7 7v4m0 0H8m4 0h4m-4-8a3 3 0 01-3-3V5a3 3 0 116 0v6a3 3 0 01-3 3z"
              />
            </svg>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div
      ref={containerRef}
      className={`voice-sphere-3d relative cursor-pointer flex items-center justify-center select-none rounded-full focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-teal-300 ${className}`}
      style={{ width: size, height: size }}
      onClick={onClick}
      onKeyDown={(e) => handleVoiceSphereKeyDown(e, onClick)}
      role="button"
      tabIndex={0}
      aria-label={accessibleName}
      aria-pressed={ariaPressed}
    />
  );
}
