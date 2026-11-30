"use client";

import React, { useEffect, useRef, useState } from "react";
import Link from "next/link";
import gsap from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import {
  ArrowRight,
  Building2,
  CalendarCheck,
  Clock,
  Compass,
  Globe2,
  HeartHandshake,
  ListOrdered,
  MapPin,
  Menu,
  Mic,
  Phone,
  ShieldCheck,
  Sparkles,
  Stethoscope,
  X,
} from "lucide-react";
import { SayViaLogo } from "@/components/ui/sayvia-logo";
import { DoctorHeroMedia } from "@/components/landing/doctor-hero-media";
import { type Department, type Doctor } from "@/lib/directory";
import { type HospitalInfo } from "@/lib/hospital-info";
import { isReducedMotion } from "@/lib/motion";

interface SayViaLandingProps {
  hospital: HospitalInfo;
  departments: Department[];
  doctors: Doctor[];
}

export function SayViaLanding({
  hospital,
  departments,
  doctors,
}: SayViaLandingProps) {
  const rootRef = useRef<HTMLDivElement>(null);
  const [navScrolled, setNavScrolled] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  const scrollToSection = (id: string) => {
    setMobileMenuOpen(false);
    const el = document.getElementById(id);
    if (el) {
      el.scrollIntoView({ behavior: isReducedMotion() ? "auto" : "smooth", block: "start" });
    }
  };

  useEffect(() => {
    const onScroll = () => setNavScrolled(window.scrollY > 24);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  useEffect(() => {
    if (isReducedMotion() || typeof window === "undefined") return;
    gsap.registerPlugin(ScrollTrigger);

    const ctx = gsap.context(() => {
      // Hero entrance timeline
      const heroTl = gsap.timeline({ defaults: { ease: "expo.out" } });
      heroTl
        .from(".hero-stagger", {
          y: 22,
          opacity: 0,
          duration: 0.7,
          stagger: 0.08,
          clearProps: "transform,opacity",
        })
        .from(
          ".hero-media-reveal",
          {
            y: 24,
            opacity: 0,
            scale: 0.98,
            duration: 0.85,
            clearProps: "transform,opacity",
          },
          "-=0.48",
        )
        .from(
          ".hero-float-card",
          {
            y: 16,
            opacity: 0,
            duration: 0.55,
            stagger: 0.07,
            clearProps: "transform,opacity",
          },
          "-=0.45",
        );

      // Scroll-triggered section reveals
      gsap.utils.toArray<HTMLElement>(".reveal-section").forEach((section) => {
        gsap.from(section, {
          y: 28,
          opacity: 0,
          duration: 0.7,
          ease: "power3.out",
          clearProps: "transform,opacity",
          scrollTrigger: {
            trigger: section,
            start: "top 84%",
            once: true,
          },
        });
      });

      gsap.utils.toArray<HTMLElement>(".reveal-grid").forEach((grid) => {
        const cards = grid.querySelectorAll(".reveal-card");
        if (!cards.length) return;
        gsap.from(cards, {
          y: 22,
          opacity: 0,
          duration: 0.55,
          stagger: 0.08,
          ease: "power3.out",
          clearProps: "transform,opacity",
          scrollTrigger: {
            trigger: grid,
            start: "top 85%",
            once: true,
          },
        });
      });
    }, rootRef);

    return () => ctx.revert();
  }, []);

  const services = [
    {
      title: "Multilingual Voice Assistant",
      description:
        "Speak naturally in English, हिन्दी, or ગુજરાતી to ask hospital questions, find clinics, or get guided support.",
      meta: "3 supported languages",
      icon: Mic,
      href: "/assistant",
      cta: "Open Voice Assistant",
      accent: "bg-[#E8F0FC] text-[#2A6ACA]",
    },
    {
      title: "Guided Appointment Booking",
      description:
        "Browse available specialists, select open consultation slots, and receive a live queue token in moments.",
      meta: `${doctors.length} specialist doctors`,
      icon: CalendarCheck,
      href: "/kiosk",
      cta: "Book Appointment",
      accent: "bg-[#ECFDF5] text-[#047857]",
    },
    {
      title: "Live Queue & Token Tracking",
      description:
        "Follow real-time consultation queue progress and token status without crowding reception desks.",
      meta: "Live WebSocket updates",
      icon: ListOrdered,
      href: "/kiosk",
      cta: "Check Queue Status",
      accent: "bg-[#F5EDE9] text-[#A65F49]",
    },
    {
      title: "Hospital Wayfinding & Directory",
      description:
        "Locate departments, consultation rooms, and accessible routes across the hospital campus.",
      meta: `${departments.length} departments`,
      icon: Compass,
      href: "/kiosk",
      cta: "Find a Location",
      accent: "bg-[#EFF2F5] text-[#0B0706]",
    },
  ];

  const journeySteps = [
    {
      step: "01",
      title: "Speak or Type",
      description:
        "Start in your preferred language—English, हिन्दी, or ગુજરાતી—using voice or touch.",
    },
    {
      step: "02",
      title: "Guided Understanding",
      description:
        "SayVia identifies the right department, doctor availability, or campus route for your visit.",
    },
    {
      step: "03",
      title: "Book or Navigate",
      description:
        "Confirm an outpatient slot, get turn-by-turn directions, or request immediate human assistance.",
    },
    {
      step: "04",
      title: "Stay Informed Live",
      description:
        "Receive your queue token and follow real-time consultation progress seamlessly.",
    },
  ];

  return (
    <div ref={rootRef} className="min-h-screen bg-[#EFF2F5] text-[#0B0706] antialiased">
      {/* SECTION 0 — STICKY EDITORIAL NAVIGATION */}
      <header
        className={`sticky top-0 z-50 transition-all duration-300 ${
          navScrolled
            ? "bg-white/95 backdrop-blur-md border-b border-[#DCE3EC] shadow-[0_6px_24px_-12px_rgba(11,22,40,0.12)]"
            : "bg-[#EFF2F5]/85 backdrop-blur-sm border-b border-transparent"
        }`}
      >
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 h-16 flex items-center justify-between gap-4">
          <a
            href="#home"
            onClick={(e) => {
              e.preventDefault();
              scrollToSection("home");
            }}
            aria-label="SayVia Home"
            className="rounded-xl focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#2A6ACA]"
          >
            <SayViaLogo variant="dark" showSubtitle subtitle="CONNECTED CARE" size="sm" />
          </a>

          <nav aria-label="Primary navigation" className="hidden md:flex items-center gap-7 text-sm font-medium text-[#334155]">
            <a
              href="#home"
              onClick={(e) => {
                e.preventDefault();
                scrollToSection("home");
              }}
              className="hover:text-[#2A6ACA] transition-colors"
            >
              Home
            </a>
            <a
              href="#about"
              onClick={(e) => {
                e.preventDefault();
                scrollToSection("about");
              }}
              className="hover:text-[#2A6ACA] transition-colors"
            >
              About
            </a>
            <a
              href="#services"
              onClick={(e) => {
                e.preventDefault();
                scrollToSection("services");
              }}
              className="hover:text-[#2A6ACA] transition-colors"
            >
              Services
            </a>
            <a
              href="#contact"
              onClick={(e) => {
                e.preventDefault();
                scrollToSection("contact");
              }}
              className="hover:text-[#2A6ACA] transition-colors"
            >
              Contact
            </a>
          </nav>

          <div className="hidden md:flex items-center gap-2.5">
            <Link
              href="/staff"
              className="px-4 py-2 rounded-full text-xs font-semibold text-[#0B0706] border border-[#AAB8C8]/70 bg-white hover:bg-[#EFF2F5] transition-colors"
            >
              Staff Login
            </Link>
            <Link
              href="/kiosk"
              className="vc-pressable px-4 py-2 rounded-full text-xs font-semibold text-white bg-[#2A6ACA] hover:bg-[#2157A8] shadow-[0_8px_20px_-6px_rgba(42,106,202,0.5)] transition-colors"
            >
              Explore SayVia
            </Link>
          </div>

          <button
            type="button"
            onClick={() => setMobileMenuOpen((prev) => !prev)}
            className="md:hidden p-2 rounded-xl border border-[#DCE3EC] bg-white text-[#0B0706]"
            aria-label={mobileMenuOpen ? "Close navigation menu" : "Open navigation menu"}
            aria-expanded={mobileMenuOpen}
          >
            {mobileMenuOpen ? <X className="w-5 h-5" /> : <Menu className="w-5 h-5" />}
          </button>
        </div>

        {/* Mobile Drawer */}
        {mobileMenuOpen && (
          <div className="md:hidden bg-white border-b border-[#DCE3EC] px-4 py-4 space-y-3">
            <div className="flex flex-col gap-2 text-sm font-medium text-[#0B0706]">
              <button type="button" onClick={() => scrollToSection("home")} className="text-left py-2">
                Home
              </button>
              <button type="button" onClick={() => scrollToSection("about")} className="text-left py-2">
                About
              </button>
              <button type="button" onClick={() => scrollToSection("services")} className="text-left py-2">
                Services
              </button>
              <button type="button" onClick={() => scrollToSection("contact")} className="text-left py-2">
                Contact
              </button>
            </div>
            <div className="pt-2 border-t border-[#EFF2F5] flex flex-col gap-2">
              <Link
                href="/staff"
                className="w-full text-center py-2.5 rounded-full border border-[#AAB8C8] text-xs font-semibold text-[#0B0706]"
              >
                Staff Login
              </Link>
              <Link
                href="/kiosk"
                onClick={() => setMobileMenuOpen(false)}
                className="w-full text-center py-2.5 rounded-full bg-[#2A6ACA] text-white text-xs font-semibold"
              >
                Explore SayVia
              </Link>
            </div>
          </div>
        )}
      </header>

      {/* SECTION 1 — HERO (MEDORA-INSPIRED ASYMMETRIC TWO-COLUMN COMPOSITION) */}
      <section
        id="home"
        className="relative overflow-hidden bg-gradient-to-b from-white via-[#F6F8FB] to-[#EFF2F5] py-6 sm:py-8 lg:py-10 lg:min-h-[calc(100vh-4rem)] flex items-center"
      >
        <div
          className="pointer-events-none absolute -top-24 -left-24 h-96 w-96 rounded-full bg-[#2A6ACA]/[0.05] blur-3xl"
          aria-hidden="true"
        />

        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-10 lg:gap-12 items-center">
            {/* Left Column: Editorial Typography & Trust Anchor */}
            <div className="lg:col-span-6 flex flex-col justify-between space-y-8">
              <div className="space-y-5">
                <p className="hero-stagger inline-flex items-center gap-2 text-xs font-semibold tracking-[0.12em] uppercase text-[#2A6ACA]">
                  <span className="h-1.5 w-1.5 rounded-full bg-[#2A6ACA]" aria-hidden="true" />
                  YOUR VOICE. YOUR WAY TO CARE.
                </p>

                <h1 className="hero-stagger font-[family-name:var(--font-display)] text-[2.5rem] sm:text-[3.35rem] lg:text-[3.75rem] font-semibold tracking-[-0.03em] leading-[1.06] text-[#0B0706]">
                  Healthcare that listens.
                  <br />
                  Care that understands.
                </h1>

                <p className="hero-stagger text-base sm:text-lg text-[#475569] leading-relaxed max-w-xl">
                  Experience a more connected healthcare journey with SayVia—combining
                  accessible hospital services, seamless communication, and patient-focused
                  assistance.
                </p>

                <div className="hero-stagger flex flex-wrap items-center gap-3.5 pt-1">
                  <Link
                    href="/kiosk"
                    className="vc-pressable inline-flex items-center gap-2 px-6 py-3.5 rounded-full bg-[#0B0706] hover:bg-[#1E293B] text-white text-sm font-semibold shadow-[0_14px_30px_-10px_rgba(11,7,6,0.35)] transition-colors"
                  >
                    <span>Explore SayVia</span>
                    <ArrowRight className="w-4 h-4" aria-hidden="true" />
                  </Link>
                  <button
                    type="button"
                    onClick={() => scrollToSection("services")}
                    className="vc-pressable inline-flex items-center gap-2 px-6 py-3.5 rounded-full bg-white hover:bg-[#EFF2F5] text-[#0B0706] border border-[#AAB8C8] text-sm font-semibold transition-colors"
                  >
                    <span>Discover Our Services</span>
                  </button>
                </div>
              </div>

              {/* Bottom-Left Trust Strip (Overlapping Doctor Avatars + Qualitative Statement) */}
              <div className="hero-stagger pt-4 border-t border-[#DCE3EC] flex flex-wrap items-center justify-between gap-4">
                <div className="flex items-center gap-3.5">
                  <div className="flex -space-x-3" aria-hidden="true">
                    <img
                      src="/images/avatar-1.jpg"
                      alt=""
                      className="h-10 w-10 rounded-full object-cover ring-2 ring-white shadow-xs"
                    />
                    <img
                      src="/images/avatar-2.jpg"
                      alt=""
                      className="h-10 w-10 rounded-full object-cover ring-2 ring-white shadow-xs"
                    />
                    <img
                      src="/images/avatar-3.jpg"
                      alt=""
                      className="h-10 w-10 rounded-full object-cover ring-2 ring-white shadow-xs"
                    />
                  </div>
                  <p className="text-xs sm:text-sm font-medium text-[#334155] max-w-[230px] leading-snug">
                    Connected care guided by dedicated clinical teams
                  </p>
                </div>

                <button
                  type="button"
                  onClick={() => scrollToSection("about")}
                  className="hidden sm:inline-flex items-center gap-2.5 text-xs font-semibold text-[#0B0706] hover:text-[#2A6ACA] transition-colors group"
                >
                  <span className="text-right leading-tight">
                    Inside Our
                    <br />
                    Hospital
                  </span>
                  <img
                    src="/images/hospital-editorial.jpg"
                    alt="Modern SayVia hospital reception"
                    className="h-11 w-11 rounded-full object-cover ring-2 ring-white shadow-sm group-hover:scale-105 transition-transform"
                  />
                </button>
              </div>
            </div>

            {/* Right Column: Doctor Visual + Layered Clinical Interface */}
            <div className="lg:col-span-6 lg:pl-4">
              <DoctorHeroMedia />
            </div>
          </div>
        </div>
      </section>

      {/* SECTION 2 — TRUST & CREDIBILITY */}
      <section className="reveal-section py-12 sm:py-16 bg-white border-y border-[#DCE3EC]">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="reveal-grid grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-6 lg:gap-8">
            {[
              {
                icon: HeartHandshake,
                title: "Patient-Centric Approach",
                text: "Designed around clarity and comfort for patients, families, and caregivers.",
              },
              {
                icon: Globe2,
                title: "Voice-First Accessibility",
                text: "Natural assistance across English, हिन्दी, and ગુજરાતી with clear visual guidance.",
              },
              {
                icon: Stethoscope,
                title: "Dedicated Medical Support",
                text: "Direct access to verified department schedules, specialist availability, and help.",
              },
              {
                icon: Building2,
                title: "Connected Hospital Services",
                text: "Unified appointments, live queue tokens, and campus wayfinding in one place.",
              },
            ].map((item) => {
              const Icon = item.icon;
              return (
                <div
                  key={item.title}
                  className="reveal-card flex items-start gap-3.5 p-4 rounded-2xl bg-[#EFF2F5]/60 border border-[#DCE3EC]/80"
                >
                  <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-white text-[#2A6ACA] border border-[#DCE3EC] shadow-2xs">
                    <Icon className="w-5 h-5" aria-hidden="true" />
                  </span>
                  <div>
                    <h2 className="font-[family-name:var(--font-display)] text-sm font-bold text-[#0B0706]">
                      {item.title}
                    </h2>
                    <p className="mt-1 text-xs text-[#5C6B7F] leading-relaxed">{item.text}</p>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </section>

      {/* SECTION 3 — ABOUT SAYVIA */}
      <section id="about" className="reveal-section py-20 lg:py-28 bg-[#EFF2F5]">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-10 lg:gap-16 items-center">
            <div className="lg:col-span-6">
              <div className="relative rounded-[24px] overflow-hidden border border-[#AAB8C8]/45 bg-white shadow-[0_24px_60px_-24px_rgba(11,22,40,0.22)]">
                <img
                  src="/images/hospital-editorial.jpg"
                  alt="Calm, sunlit SayVia hospital reception lounge"
                  loading="lazy"
                  className="w-full aspect-[4/3] object-cover"
                />
                <div className="p-5 sm:p-6 bg-white flex items-center justify-between gap-4 border-t border-[#EFF2F5]">
                  <div>
                    <p className="text-xs font-semibold text-[#2A6ACA] uppercase tracking-wider">
                      Say + Via · A Way Forward
                    </p>
                    <p className="text-sm font-semibold text-[#0B0706] mt-0.5">
                      {hospital.name}
                    </p>
                  </div>
                  <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-[#EFF2F5] text-xs font-medium text-[#334155]">
                    <ShieldCheck className="w-3.5 h-3.5 text-[#2A6ACA]" aria-hidden="true" />
                    Clinical Clarity
                  </span>
                </div>
              </div>
            </div>

            <div className="lg:col-span-6 space-y-6">
              <p className="text-xs font-semibold tracking-[0.12em] uppercase text-[#A65F49]">
                About SayVia
              </p>
              <h2 className="font-[family-name:var(--font-display)] text-3xl sm:text-4xl lg:text-[2.65rem] font-semibold tracking-[-0.025em] leading-[1.12] text-[#0B0706]">
                Healthcare is more than treatment. It&apos;s communication, connection, and care.
              </h2>
              <p className="text-base text-[#475569] leading-relaxed">
                SayVia—from <em>Say</em> and <em>Via</em>, &ldquo;a way forward&rdquo;—bridges the
                moment a patient walks into a hospital or opens a screen to the moment they meet
                their care team.
              </p>
              <p className="text-base text-[#475569] leading-relaxed">
                By uniting natural voice assistance, real-time queue visibility, and clear campus
                navigation, SayVia reduces confusion for patients and families while giving clinical
                staff calm, structured coordination.
              </p>

              <div className="pt-2 flex flex-wrap items-center gap-4">
                <Link
                  href="/assistant"
                  className="vc-pressable inline-flex items-center gap-2 px-5 py-3 rounded-full bg-[#2A6ACA] hover:bg-[#2157A8] text-white text-sm font-semibold transition-colors"
                >
                  <Mic className="w-4 h-4" aria-hidden="true" />
                  <span>Try Voice Assistant</span>
                </Link>
                <button
                  type="button"
                  onClick={() => scrollToSection("how-it-works")}
                  className="text-sm font-semibold text-[#0B0706] hover:text-[#2A6ACA] inline-flex items-center gap-1.5 transition-colors"
                >
                  <span>See how it works</span>
                  <ArrowRight className="w-4 h-4" aria-hidden="true" />
                </button>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* SECTION 4 — OUR SERVICES */}
      <section id="services" className="reveal-section py-20 lg:py-28 bg-white border-y border-[#DCE3EC]">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="max-w-2xl space-y-3 mb-12">
            <p className="text-xs font-semibold tracking-[0.12em] uppercase text-[#2A6ACA]">
              Our Services
            </p>
            <h2 className="font-[family-name:var(--font-display)] text-3xl sm:text-4xl font-semibold tracking-[-0.025em] text-[#0B0706]">
              Connected hospital workflows, ready when you arrive
            </h2>
            <p className="text-base text-[#5C6B7F]">
              Every capability below is powered directly by our live hospital directory, appointment
              engine, and real-time queue system.
            </p>
          </div>

          <div className="reveal-grid grid grid-cols-1 md:grid-cols-2 gap-6">
            {services.map((service) => {
              const Icon = service.icon;
              return (
                <div
                  key={service.title}
                  className="reveal-card group rounded-[20px] bg-[#EFF2F5]/55 hover:bg-white border border-[#DCE3EC] hover:border-[#2A6ACA]/45 p-6 sm:p-8 transition-all duration-200 hover:shadow-[0_18px_40px_-18px_rgba(42,106,202,0.22)] flex flex-col justify-between gap-6"
                >
                  <div className="space-y-4">
                    <div className="flex items-center justify-between gap-3">
                      <span
                        className={`inline-flex h-12 w-12 items-center justify-center rounded-2xl ${service.accent}`}
                      >
                        <Icon className="w-5 h-5" aria-hidden="true" />
                      </span>
                      <span className="text-xs font-mono font-medium text-[#5C6B7F] bg-white px-3 py-1 rounded-full border border-[#DCE3EC]">
                        {service.meta}
                      </span>
                    </div>
                    <h3 className="font-[family-name:var(--font-display)] text-xl font-semibold text-[#0B0706]">
                      {service.title}
                    </h3>
                    <p className="text-sm text-[#475569] leading-relaxed">{service.description}</p>
                  </div>

                  <div>
                    <Link
                      href={service.href}
                      className="inline-flex items-center gap-2 text-sm font-semibold text-[#2A6ACA] group-hover:gap-3 transition-all"
                    >
                      <span>{service.cta}</span>
                      <ArrowRight className="w-4 h-4" aria-hidden="true" />
                    </Link>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </section>

      {/* SECTION 5 — HOW IT WORKS (HORIZONTAL DESKTOP / VERTICAL MOBILE) */}
      <section id="how-it-works" className="reveal-section py-20 lg:py-28 bg-[#EFF2F5]">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="text-center max-w-2xl mx-auto space-y-3 mb-14">
            <p className="text-xs font-semibold tracking-[0.12em] uppercase text-[#2A6ACA]">
              How SayVia Works
            </p>
            <h2 className="font-[family-name:var(--font-display)] text-3xl sm:text-4xl font-semibold tracking-[-0.025em] text-[#0B0706]">
              A calmer path from arrival to consultation
            </h2>
          </div>

          <div className="reveal-grid relative grid grid-cols-1 lg:grid-cols-4 gap-6">
            {/* Horizontal connecting line on desktop */}
            <div
              className="hidden lg:block absolute top-8 left-[10%] right-[10%] h-px bg-[#AAB8C8]/70"
              aria-hidden="true"
            />

            {journeySteps.map((item) => (
              <div
                key={item.step}
                className="reveal-card relative bg-white rounded-[20px] p-6 border border-[#DCE3EC] shadow-2xs flex flex-col gap-4"
              >
                <span className="relative z-10 inline-flex h-11 w-11 items-center justify-center rounded-full bg-[#2A6ACA] text-white font-mono text-xs font-bold shadow-[0_8px_18px_-6px_rgba(42,106,202,0.55)]">
                  {item.step}
                </span>
                <h3 className="font-[family-name:var(--font-display)] text-lg font-semibold text-[#0B0706]">
                  {item.title}
                </h3>
                <p className="text-sm text-[#5C6B7F] leading-relaxed">{item.description}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* SECTION 6 — WHY SAYVIA (DISTINCT EDITORIAL CONTRAST COMPOSITION) */}
      <section className="reveal-section py-20 lg:py-28 bg-[#0B1628] text-white overflow-hidden relative">
        <div
          className="pointer-events-none absolute -top-28 right-0 h-96 w-96 rounded-full bg-[#2A6ACA]/20 blur-3xl"
          aria-hidden="true"
        />
        <div
          className="pointer-events-none absolute bottom-0 left-0 h-72 w-72 rounded-full bg-[#A65F49]/15 blur-3xl"
          aria-hidden="true"
        />

        <div className="relative max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 grid grid-cols-1 lg:grid-cols-12 gap-12 items-center">
          <div className="lg:col-span-6 space-y-6">
            <p className="text-xs font-semibold tracking-[0.12em] uppercase text-[#6F8FBF]">
              Why SayVia
            </p>
            <h2 className="font-[family-name:var(--font-display)] text-3xl sm:text-4xl lg:text-[2.65rem] font-semibold tracking-[-0.025em] leading-[1.12]">
              Designed so every patient feels heard, not hurried.
            </h2>
            <p className="text-base text-[#AAB8C8] leading-relaxed max-w-xl">
              Your voice. Your way to care. SayVia pairs warm human design with structured hospital
              reliability—eliminating language barriers and long reception uncertainty.
            </p>

            <div className="flex flex-wrap gap-2.5 pt-1">
              <span className="px-3.5 py-1.5 rounded-full bg-white/10 border border-white/15 text-xs font-medium">
                English · en-IN
              </span>
              <span lang="hi-IN" className="px-3.5 py-1.5 rounded-full bg-white/10 border border-white/15 text-xs font-medium">
                हिन्दी · hi-IN
              </span>
              <span lang="gu-IN" className="px-3.5 py-1.5 rounded-full bg-white/10 border border-white/15 text-xs font-medium">
                ગુજરાતી · gu-IN
              </span>
            </div>
          </div>

          <div className="lg:col-span-6 space-y-4">
            {[
              {
                label: "Accessibility First",
                detail:
                  "Large legible typography, keyboard-navigable controls, and reduced-motion support across every screen.",
                accent: "border-l-[#2A6ACA]",
              },
              {
                label: "Human Warmth + Clinical Rigor",
                detail:
                  "Grounded strictly in verified hospital schedules, rooms, and live department records.",
                accent: "border-l-[#A65F49]",
              },
              {
                label: "Multi-Hospital & Staff Ready",
                detail:
                  "Role-based clinical workspaces keep patient records isolated, audited, and responsive.",
                accent: "border-l-[#6F8FBF]",
              },
            ].map((point) => (
              <div
                key={point.label}
                className={`rounded-2xl bg-white/[0.06] border border-white/10 border-l-4 ${point.accent} p-5 sm:p-6`}
              >
                <h3 className="font-[family-name:var(--font-display)] text-base font-semibold text-white">
                  {point.label}
                </h3>
                <p className="mt-1.5 text-sm text-[#AAB8C8] leading-relaxed">{point.detail}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* SECTION 7 — FINAL CALL TO ACTION */}
      <section className="reveal-section py-20 bg-white border-b border-[#DCE3EC]">
        <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="rounded-[28px] bg-gradient-to-br from-[#EFF2F5] via-white to-[#E8F0FC] border border-[#C2D5F2] p-8 sm:p-12 lg:p-14 text-center space-y-6 shadow-[0_24px_60px_-28px_rgba(42,106,202,0.28)]">
            <span className="inline-flex items-center gap-2 px-3.5 py-1 rounded-full bg-white border border-[#DCE3EC] text-xs font-semibold text-[#2A6ACA]">
              <Sparkles className="w-3.5 h-3.5" aria-hidden="true" />
              Your voice. Your way to care.
            </span>
            <h2 className="font-[family-name:var(--font-display)] text-3xl sm:text-4xl lg:text-[2.75rem] font-semibold tracking-[-0.025em] leading-[1.1] text-[#0B0706] max-w-2xl mx-auto">
              Better healthcare begins with better communication.
            </h2>
            <p className="text-base text-[#475569] max-w-xl mx-auto leading-relaxed">
              Discover a more accessible and connected healthcare experience with SayVia—open our
              interactive Patient Kiosk or launch the Voice Assistant directly.
            </p>
            <div className="flex flex-wrap items-center justify-center gap-3.5 pt-2">
              <Link
                href="/kiosk"
                className="vc-pressable inline-flex items-center gap-2 px-7 py-3.5 rounded-full bg-[#2A6ACA] hover:bg-[#2157A8] text-white text-sm font-semibold shadow-[0_14px_30px_-10px_rgba(42,106,202,0.5)] transition-colors"
              >
                <span>Get Started</span>
                <ArrowRight className="w-4 h-4" aria-hidden="true" />
              </Link>
              <Link
                href="/assistant"
                className="vc-pressable inline-flex items-center gap-2 px-6 py-3.5 rounded-full bg-white hover:bg-[#EFF2F5] text-[#0B0706] border border-[#AAB8C8] text-sm font-semibold transition-colors"
              >
                <Mic className="w-4 h-4 text-[#2A6ACA]" aria-hidden="true" />
                <span>Launch Voice Assistant</span>
              </Link>
            </div>
          </div>
        </div>
      </section>

      {/* SECTION 8 — FOOTER */}
      <footer id="contact" className="bg-[#0B1628] text-white pt-16 pb-10 border-t border-white/10">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="grid grid-cols-1 md:grid-cols-12 gap-10 pb-12 border-b border-white/10">
            <div className="md:col-span-5 space-y-4">
              <SayViaLogo variant="light" showSubtitle subtitle="CONNECTED CARE" />
              <p className="text-sm text-[#AAB8C8] max-w-sm leading-relaxed">
                Your voice. Your way to care. A hospital-focused digital healthcare platform built
                around human voice, clarity, and connected care.
              </p>
            </div>

            <div className="md:col-span-2 space-y-3">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-[#6F8FBF]">
                Navigation
              </h3>
              <ul className="space-y-2 text-sm text-[#AAB8C8]">
                <li>
                  <button type="button" onClick={() => scrollToSection("home")} className="hover:text-white">
                    Home
                  </button>
                </li>
                <li>
                  <button type="button" onClick={() => scrollToSection("about")} className="hover:text-white">
                    About
                  </button>
                </li>
                <li>
                  <button type="button" onClick={() => scrollToSection("services")} className="hover:text-white">
                    Services
                  </button>
                </li>
                <li>
                  <Link href="/staff" className="hover:text-white">
                    Staff Portal
                  </Link>
                </li>
              </ul>
            </div>

            <div className="md:col-span-2 space-y-3">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-[#6F8FBF]">
                Services
              </h3>
              <ul className="space-y-2 text-sm text-[#AAB8C8]">
                <li>
                  <Link href="/assistant" className="hover:text-white">
                    Voice Assistant
                  </Link>
                </li>
                <li>
                  <Link href="/kiosk" className="hover:text-white">
                    Book Appointment
                  </Link>
                </li>
                <li>
                  <Link href="/kiosk" className="hover:text-white">
                    Live Queue Status
                  </Link>
                </li>
                <li>
                  <Link href="/kiosk" className="hover:text-white">
                    Hospital Navigation
                  </Link>
                </li>
              </ul>
            </div>

            <div className="md:col-span-3 space-y-3">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-[#6F8FBF]">
                Hospital Contact
              </h3>
              <ul className="space-y-2.5 text-sm text-[#AAB8C8]">
                <li className="flex items-start gap-2">
                  <MapPin className="w-4 h-4 text-[#6F8FBF] shrink-0 mt-0.5" aria-hidden="true" />
                  <span>{hospital.address}</span>
                </li>
                <li className="flex items-center gap-2">
                  <Phone className="w-4 h-4 text-[#6F8FBF] shrink-0" aria-hidden="true" />
                  <span>{hospital.phone}</span>
                </li>
                <li className="flex items-start gap-2">
                  <Clock className="w-4 h-4 text-[#6F8FBF] shrink-0 mt-0.5" aria-hidden="true" />
                  <span>{hospital.opening_hours}</span>
                </li>
              </ul>
            </div>
          </div>

          <div className="pt-8 flex flex-col sm:flex-row items-center justify-between gap-4 text-xs text-[#AAB8C8]">
            <p>© 2026 SayVia. All rights reserved.</p>
            <div className="flex items-center gap-5">
              <span>Voice audio is processed only with explicit patient consent.</span>
              <Link href="/staff" className="hover:text-white">
                Staff Access
              </Link>
            </div>
          </div>
        </div>
      </footer>
    </div>
  );
}
