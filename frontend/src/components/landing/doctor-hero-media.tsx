"use client";

import React, { useEffect, useRef } from "react";
import Link from "next/link";
import {
  Activity,
  Building2,
  HeartHandshake,
  MessageSquare,
  Mic,
  Settings,
  Sparkles,
  Video,
} from "lucide-react";
import { isReducedMotion } from "@/lib/motion";

interface DoctorHeroMediaProps {
  videoSrc?: string;
}

export function DoctorHeroMedia({ videoSrc }: DoctorHeroMediaProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const pillsRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (isReducedMotion()) return;
    const el = containerRef.current;
    if (!el) return;

    const handleMove = (event: MouseEvent) => {
      const rect = el.getBoundingClientRect();
      const x = ((event.clientX - rect.left) / rect.width - 0.5) * 8;
      const y = ((event.clientY - rect.top) / rect.height - 0.5) * 8;
      if (pillsRef.current) {
        pillsRef.current.style.transform = `translate3d(${x * -0.6}px, ${y * -0.6}px, 0)`;
      }
    };

    const handleLeave = () => {
      if (pillsRef.current) {
        pillsRef.current.style.transform = "translate3d(0, 0, 0)";
      }
    };

    el.addEventListener("mousemove", handleMove);
    el.addEventListener("mouseleave", handleLeave);
    return () => {
      el.removeEventListener("mousemove", handleMove);
      el.removeEventListener("mouseleave", handleLeave);
    };
  }, []);

  return (
    <div
      ref={containerRef}
      className="hero-media-reveal relative w-full rounded-[24px] bg-gradient-to-br from-[#6F8FBF] via-[#5A81BC] to-[#2A6ACA] p-4 sm:p-5 lg:p-6 shadow-[0_28px_70px_-22px_rgba(42,106,202,0.42)] overflow-visible"
    >
      {/* Top Utility Bar inside Hero Panel */}
      <div className="relative z-20 flex items-center justify-between gap-2 pb-3 sm:pb-4">
        <div className="flex items-center gap-3 text-white/95 text-xs font-medium leading-snug">
          <span className="inline-flex h-2 w-2 rounded-full bg-emerald-300 shadow-[0_0_8px_rgba(110,231,183,0.9)]" />
          <span>Voice-first hospital guidance · Multilingual support</span>
        </div>
        <div className="hidden sm:flex items-center gap-2">
          <Link
            href="/staff"
            className="px-3.5 py-1.5 rounded-full border border-white/40 bg-white/10 hover:bg-white/20 text-white text-xs font-semibold transition-colors"
          >
            Staff Sign in
          </Link>
          <Link
            href="/kiosk"
            className="px-3.5 py-1.5 rounded-full bg-white text-[#0B0706] hover:bg-[#EFF2F5] text-xs font-semibold transition-colors shadow-xs"
          >
            Open Kiosk
          </Link>
        </div>
      </div>

      {/* Main Doctor Portrait / Video Frame */}
      <div className="relative aspect-[4/4.2] sm:aspect-[4/4.0] w-full rounded-[20px] overflow-hidden bg-[#6F8FBF]/40 border border-white/25">
        {videoSrc ? (
          <video
            className="w-full h-full object-cover object-top"
            autoPlay
            loop
            muted
            playsInline
            poster="/images/doctor-hero.jpg"
            aria-label="SayVia clinical physician welcoming patients"
          >
            <source src={videoSrc} type="video/mp4" />
          </video>
        ) : (
          <img
            src="/images/doctor-hero.jpg"
            alt="SayVia clinical physician in white coat and light blue scrubs"
            className="w-full h-full object-cover object-top select-none"
            loading="eager"
          />
        )}

        {/* Subtle bottom gradient for control bar legibility */}
        <div
          className="pointer-events-none absolute inset-x-0 bottom-0 h-28 bg-gradient-to-t from-[#0B1628]/45 via-[#0B1628]/10 to-transparent"
          aria-hidden="true"
        />

        {/* Top-Right Patient Picture-in-Picture Card */}
        <div className="hero-float-card hidden sm:block absolute top-3.5 right-3.5 z-20 w-24 md:w-28 aspect-[3/4] rounded-[16px] overflow-hidden border-2 border-white/95 shadow-[0_14px_30px_-10px_rgba(11,22,40,0.45)] bg-white">
          <img
            src="/images/patient-pip.jpg"
            alt="Patient connecting comfortably from home via SayVia"
            className="w-full h-full object-cover"
          />
          <span className="absolute bottom-1.5 left-1.5 inline-flex items-center gap-1 rounded-full bg-[#0B1628]/75 px-2 py-0.5 text-[9px] font-semibold text-white">
            <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
            Patient
          </span>
        </div>

        {/* Bottom Consultation Control Bar */}
        <div className="hero-float-card absolute bottom-3.5 right-3.5 z-20 flex items-center gap-2 rounded-full bg-white/95 px-2.5 py-2 border border-[#AAB8C8]/45 shadow-[0_14px_30px_-10px_rgba(11,22,40,0.3)]">
          <Link
            href="/kiosk"
            aria-label="Explore patient kiosk"
            className="h-9 w-9 rounded-full bg-[#EFF2F5] hover:bg-[#E2E8F0] text-[#0B0706] flex items-center justify-center transition-colors"
          >
            <Video className="w-4 h-4" aria-hidden="true" />
          </Link>
          <Link
            href="/assistant"
            aria-label="Open SayVia voice assistant"
            className="h-9 w-9 rounded-full bg-[#2A6ACA] hover:bg-[#2157A8] text-white flex items-center justify-center transition-colors shadow-xs"
          >
            <Mic className="w-4 h-4" aria-hidden="true" />
          </Link>
          <Link
            href="/kiosk"
            aria-label="Open hospital directory and queue"
            className="h-9 w-9 rounded-full bg-[#EFF2F5] hover:bg-[#E2E8F0] text-[#0B0706] flex items-center justify-center transition-colors"
          >
            <MessageSquare className="w-4 h-4" aria-hidden="true" />
          </Link>
          <Link
            href="/staff"
            aria-label="Staff portal"
            className="h-9 w-9 rounded-full bg-[#0B0706] hover:bg-[#1E293B] text-white flex items-center justify-center transition-colors"
          >
            <Settings className="w-4 h-4" aria-hidden="true" />
          </Link>
        </div>
      </div>

      {/* Left-Edge Floating Service Pills (Desktop & Tablet) */}
      <div
        ref={pillsRef}
        className="hidden md:flex flex-col items-start gap-2.5 absolute -left-8 lg:-left-10 bottom-14 z-30 transition-transform duration-300 ease-out pointer-events-none"
      >
        <div className="hero-float-card inline-flex h-10 w-10 items-center justify-center rounded-full bg-white border border-[#AAB8C8]/50 shadow-[0_12px_26px_-8px_rgba(11,22,40,0.22)] text-[#2A6ACA]">
          <Sparkles className="w-4 h-4" aria-hidden="true" />
        </div>
        <div className="hero-float-card inline-flex items-center gap-2.5 rounded-full bg-white/96 px-4 py-2 border border-[#AAB8C8]/45 shadow-[0_14px_28px_-10px_rgba(11,22,40,0.18)] text-xs font-semibold text-[#0B0706]">
          <span className="flex h-5 w-5 items-center justify-center rounded-full bg-[#2A6ACA] text-white">
            <Activity className="w-3 h-3" aria-hidden="true" />
          </span>
          <span>24/7 Voice &amp; Virtual Care</span>
        </div>
        <div className="hero-float-card inline-flex items-center gap-2.5 rounded-full bg-white/96 px-4 py-2 border border-[#AAB8C8]/45 shadow-[0_14px_28px_-10px_rgba(11,22,40,0.18)] text-xs font-semibold text-[#0B0706]">
          <span className="flex h-5 w-5 items-center justify-center rounded-full bg-[#6F8FBF] text-white">
            <Building2 className="w-3 h-3" aria-hidden="true" />
          </span>
          <span>Connected Hospital Network</span>
        </div>
        <div className="hero-float-card inline-flex items-center gap-2.5 rounded-full bg-white/96 px-4 py-2 border border-[#AAB8C8]/45 shadow-[0_14px_28px_-10px_rgba(11,22,40,0.18)] text-xs font-semibold text-[#0B0706]">
          <span className="flex h-5 w-5 items-center justify-center rounded-full bg-[#A65F49] text-white">
            <HeartHandshake className="w-3 h-3" aria-hidden="true" />
          </span>
          <span>Patient Assistance</span>
        </div>
      </div>
    </div>
  );
}
