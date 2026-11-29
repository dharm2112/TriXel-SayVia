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
  size = 320,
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

      const sphereGroup = new THREE.Group();
      scene.add(sphereGroup);

      // Color Palette based on Inspiration & Assistant State
      const palette = {
        idle: {
          core: 0x00f2fe,
          ringA: 0x00c6ff,
          ringB: 0x0072ff,
          accent: 0x38ef7d,
          glow: 0x00f2fe,
        },
        listening: {
          core: 0x00f5d4,
          ringA: 0x00bbf9,
          ringB: 0x4361ee,
          accent: 0x7209b7,
          glow: 0x00f5d4,
        },
        processing: {
          core: 0x8a2be2,
          ringA: 0x4facfe,
          ringB: 0x00f2fe,
          accent: 0xff007f,
          glow: 0x7928ca,
        },
        speaking: {
          core: 0x00f2fe,
          ringA: 0x4facfe,
          ringB: 0x6b11ff,
          accent: 0x00f5d4,
          glow: 0x00f2fe,
        },
        error: {
          core: 0xff4b4b,
          ringA: 0xff416c,
          ringB: 0xff4b2b,
          accent: 0xff8c00,
          glow: 0xff416c,
        },
      };

      const currentColors = palette[state];

      // 1. Inner Glowing Plasma Core
      const coreGeo = new THREE.SphereGeometry(0.85, 32, 32);
      const coreMat = new THREE.MeshBasicMaterial({
        color: currentColors.core,
        transparent: true,
        opacity: 0.88,
      });
      const coreSphere = new THREE.Mesh(coreGeo, coreMat);
      sphereGroup.add(coreSphere);

      // 2. Iconic "Orbit" Sliced Latitudinal Ribs
      // Stack of distinct horizontal rings following a spherical envelope R = 1.3
      const R = 1.3;
      const numRings = 14;
      const rings: {
        mesh: THREE.Mesh;
        baseY: number;
        baseRadius: number;
        phase: number;
      }[] = [];

      for (let i = 0; i < numRings; i++) {
        // y coordinates from -1.15 to +1.15
        const norm = (i / (numRings - 1)) * 2 - 1; // -1 to 1
        const y = norm * (R * 0.88);
        const radius = Math.sqrt(Math.max(0.1, R * R - y * y));

        // Create segmented horizontal band ring
        const ringGeo = new THREE.CylinderGeometry(radius, radius, 0.075, 48, 1, true);
        const colorLerp = new THREE.Color(currentColors.ringA).lerp(
          new THREE.Color(currentColors.ringB),
          (norm + 1) / 2,
        );

        const ringMat = new THREE.MeshPhysicalMaterial({
          color: colorLerp,
          emissive: colorLerp,
          emissiveIntensity: 0.7,
          roughness: 0.1,
          metalness: 0.2,
          clearcoat: 1.0,
          clearcoatRoughness: 0.1,
          side: THREE.DoubleSide,
          transparent: true,
          opacity: 0.92,
        });

        const ringMesh = new THREE.Mesh(ringGeo, ringMat);
        ringMesh.position.y = y;
        sphereGroup.add(ringMesh);

        rings.push({
          mesh: ringMesh,
          baseY: y,
          baseRadius: radius,
          phase: (i / numRings) * Math.PI * 2,
        });
      }

      // 3. Equatorial Luminous Halo Ring
      const haloGeo = new THREE.TorusGeometry(1.5, 0.02, 16, 80);
      const haloMat = new THREE.MeshBasicMaterial({
        color: currentColors.accent,
        transparent: true,
        opacity: 0.65,
        blending: THREE.AdditiveBlending,
      });
      const haloRing = new THREE.Mesh(haloGeo, haloMat);
      haloRing.rotation.x = Math.PI / 2;
      sphereGroup.add(haloRing);

      // 4. Ambient Point Lights for Depth
      const pointLight1 = new THREE.PointLight(currentColors.core, 3.5, 8);
      pointLight1.position.set(0, 0, 0);
      scene.add(pointLight1);

      const pointLight2 = new THREE.PointLight(currentColors.ringB, 2, 6);
      pointLight2.position.set(-2, 2, 2);
      scene.add(pointLight2);

      const ambientLight = new THREE.AmbientLight(0xffffff, 0.7);
      scene.add(ambientLight);

      const clock = new THREE.Clock();

      const animate = () => {
        animationFrameId = requestAnimationFrame(animate);
        const time = clock.getElapsedTime();

        let waveSpeed = 1.2;
        let pulseAmplitude = 0.08;
        let rotationRate = 0.25;

        if (state === "listening") {
          waveSpeed = 3.5;
          pulseAmplitude = 0.22;
          rotationRate = 0.55;
        } else if (state === "processing") {
          waveSpeed = 4.0;
          pulseAmplitude = 0.15;
          rotationRate = 1.1;
        } else if (state === "speaking") {
          waveSpeed = 2.4;
          pulseAmplitude = 0.28;
          rotationRate = 0.35;
        }

        // Animate each latitudinal rib organically
        rings.forEach((r, idx) => {
          // Acoustic undulation
          const acousticWave = Math.sin(time * waveSpeed + r.phase);
          const scaleMod = 1 + acousticWave * pulseAmplitude;
          r.mesh.scale.set(scaleMod, 1, scaleMod);

          // Subtle harmonic vertical breathing
          r.mesh.position.y = r.baseY + Math.cos(time * 1.5 + idx * 0.4) * 0.02;

          // Counter-rotate alternate rings slightly
          if (idx % 2 === 0) {
            r.mesh.rotation.y = time * 0.1;
          } else {
            r.mesh.rotation.y = -time * 0.08;
          }
        });

        // Core pulsing
        const corePulse = 1 + Math.sin(time * waveSpeed * 1.2) * (pulseAmplitude * 0.7);
        coreSphere.scale.set(corePulse, corePulse, corePulse);

        // Entire sphere gentle attitude wobble & rotation
        sphereGroup.rotation.y = time * rotationRate * 0.3;
        sphereGroup.rotation.x = Math.sin(time * 0.4) * 0.12;
        sphereGroup.rotation.z = Math.cos(time * 0.3) * 0.08;

        // Halo precession
        haloRing.rotation.z = time * 0.3;
        haloRing.scale.setScalar(1 + Math.sin(time * 2) * 0.04);

        renderer?.render(scene!, camera!);
      };

      animate();
    } catch {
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

  // Fallback if WebGL unavailable or user prefers reduced motion
  if (!webglSupported || reducedMotion) {
    const pulseColors: Record<AssistantVisualState, string> = {
      idle: "bg-gradient-to-tr from-cyan-500 via-blue-600 to-indigo-700 shadow-cyan-500/40",
      listening: reducedMotion
        ? "bg-gradient-to-tr from-emerald-400 via-cyan-500 to-blue-600 shadow-emerald-500/50"
        : "bg-gradient-to-tr from-emerald-400 via-cyan-500 to-blue-600 shadow-emerald-500/50 animate-pulse",
      processing: reducedMotion
        ? "bg-gradient-to-tr from-purple-500 via-indigo-600 to-cyan-500 shadow-purple-500/50"
        : "bg-gradient-to-tr from-purple-500 via-indigo-600 to-cyan-500 shadow-purple-500/50 animate-spin",
      speaking: "bg-gradient-to-tr from-cyan-400 via-blue-500 to-purple-600 shadow-blue-500/50",
      error: "bg-gradient-to-tr from-rose-500 via-amber-500 to-red-600 shadow-rose-500/40",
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
          className={`w-40 h-40 rounded-full transition-all duration-500 shadow-2xl flex items-center justify-center ${pulseColors[state]}`}
        >
          <div className="w-28 h-28 rounded-full bg-slate-950/40 backdrop-blur-md border border-white/40 flex items-center justify-center">
            <div className="space-y-1 text-center">
              <span className="block text-[10px] font-bold tracking-widest text-cyan-300 uppercase font-mono">
                ORBIT
              </span>
              <span className="block text-xs font-black text-white uppercase tracking-wider">
                {state}
              </span>
            </div>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div
      className={`voice-sphere-wrapper relative flex flex-col items-center justify-center select-none rounded-full focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-teal-300 ${className}`}
      onClick={onClick}
      onKeyDown={(e) => handleVoiceSphereKeyDown(e, onClick)}
      role="button"
      tabIndex={0}
      aria-label={accessibleName}
      aria-pressed={ariaPressed}
    >
      {/* HUD Header Inspired by "ORBIT - AI VOICE ASSISTANT / LISTEN" */}
      <div className="absolute top-2 text-center pointer-events-none z-10 space-y-0.5">
        <span className="text-[10px] font-bold tracking-[0.25em] text-cyan-400/90 uppercase font-mono block">
          ORBIT · AI VOICE ASSISTANT
        </span>
        <span className="text-xs font-black tracking-widest text-white uppercase block animate-pulse">
          {state === "listening" ? "LISTEN" : state === "processing" ? "THINKING" : state === "speaking" ? "SPEAKING" : "STANDBY"}
        </span>
      </div>

      {/* Ambient Neon Radial Aura */}
      <div
        className="absolute inset-0 rounded-full pointer-events-none filter blur-2xl opacity-45 -z-10 transition-colors duration-500"
        style={{
          background:
            state === "listening"
              ? "radial-gradient(circle, rgba(0,245,212,0.45) 0%, rgba(67,97,238,0.2) 60%, transparent 80%)"
              : state === "processing"
              ? "radial-gradient(circle, rgba(138,43,226,0.5) 0%, rgba(0,242,254,0.2) 60%, transparent 80%)"
              : "radial-gradient(circle, rgba(0,242,254,0.4) 0%, rgba(58,123,213,0.25) 50%, transparent 75%)",
        }}
      />

      {/* 3D WebGL Canvas */}
      <div
        ref={containerRef}
        className="voice-sphere-3d relative cursor-pointer flex items-center justify-center"
        style={{ width: size, height: size }}
      />
    </div>
  );
}
