"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ShieldCheck } from "lucide-react";
import { AppointmentBookingFlow } from "./appointment-booking-flow";
import { DoctorDirectoryView } from "./doctor-directory-view";
import { EmergencyModal } from "./emergency-modal";
import { FaqView } from "./faq-view";
import { KioskHeader } from "./kiosk-header";
import { KioskHome } from "./kiosk-home";
import { KioskInactivityModal } from "./kiosk-inactivity-modal";
import { NavigationMapView } from "./navigation-map-view";
import { QueueStatusView } from "./queue-status-view";
import { type Department, type Doctor, type Location } from "@/lib/directory";
import { type HospitalInfo } from "@/lib/hospital-info";
import { TRANSLATIONS } from "@/lib/i18n";
import { type VoiceLanguage } from "@/lib/voice";

export type KioskScreen = "home" | "doctors" | "booking" | "navigation" | "faqs" | "queue";

interface KioskLayoutProps {
  initialScreen?: KioskScreen;
  hospital: HospitalInfo;
  departments: Department[];
  doctors: Doctor[];
  locations: Location[];
}

export function KioskLayout({
  initialScreen = "home",
  hospital,
  departments,
  doctors,
  locations,
}: KioskLayoutProps) {
  const [language, setLanguage] = useState<VoiceLanguage>("en-IN");
  const [currentScreen, setCurrentScreen] = useState<KioskScreen>(initialScreen);
  const [selectedDoctorForBooking, setSelectedDoctorForBooking] = useState<Doctor | null>(null);
  const [initialMapDestination, setInitialMapDestination] = useState<string | undefined>(undefined);

  const navigateKioskScreen = useCallback((nextScreen: KioskScreen) => {
    setCurrentScreen((prev) => {
      if (prev === nextScreen) return prev;
      if (typeof window !== "undefined") {
        window.history.pushState({ kioskScreen: nextScreen }, "", nextScreen === "home" ? "/kiosk" : "/kiosk?view=" + nextScreen);
      }
      return nextScreen;
    });
  }, []);

  useEffect(() => {
    if (typeof window === "undefined") return;
    if (!window.history.state || !("kioskScreen" in window.history.state)) {
      window.history.replaceState({ kioskScreen: initialScreen }, "");
    }
    const onPopState = (event: PopStateEvent) => {
      const targetScreen = (event.state as { kioskScreen?: KioskScreen } | null)?.kioskScreen;
      if (targetScreen) {
        setCurrentScreen(targetScreen);
        if (targetScreen === "home") {
          setSelectedDoctorForBooking(null);
          setInitialMapDestination(undefined);
        }
      } else {
        setCurrentScreen("home");
      }
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, [initialScreen]);

  // Modals
  const [isEmergencyOpen, setIsEmergencyOpen] = useState(false);
  const [isInactivityOpen, setIsInactivityOpen] = useState(false);

  const t = TRANSLATIONS[language];

  // Synchronize document root lang with the active kiosk language
  useEffect(() => {
    const previousLanguage = document.documentElement.lang;
    document.documentElement.lang = language;
    return () => {
      document.documentElement.lang = previousLanguage;
    };
  }, [language]);

  // Inactivity Timer (90 seconds of no interaction -> prompts countdown)
  const idleTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const resetIdleTimer = useCallback(() => {
    if (idleTimerRef.current) clearTimeout(idleTimerRef.current);

    // Only set inactivity timeout if not already on the home screen
    idleTimerRef.current = setTimeout(() => {
      setIsInactivityOpen(true);
    }, 90_000);
  }, []);

  useEffect(() => {
    const onUserAction = () => {
      resetIdleTimer();
    };

    window.addEventListener("pointerdown", onUserAction);
    window.addEventListener("keydown", onUserAction);
    window.addEventListener("touchstart", onUserAction);

    resetIdleTimer();

    return () => {
      if (idleTimerRef.current) clearTimeout(idleTimerRef.current);
      window.removeEventListener("pointerdown", onUserAction);
      window.removeEventListener("keydown", onUserAction);
      window.removeEventListener("touchstart", onUserAction);
    };
  }, [resetIdleTimer]);

  const handleInactivityTimeout = () => {
    setIsInactivityOpen(false);
    window.history.replaceState({ kioskScreen: "home" }, "", "/kiosk");
    setCurrentScreen("home");
    setSelectedDoctorForBooking(null);
  };

  const handleSelectDoctorToBook = (doc: Doctor) => {
    setSelectedDoctorForBooking(doc);
    navigateKioskScreen("booking");
  };

  const handleNavigateToClinicOnMap = (locationName: string) => {
    setInitialMapDestination(locationName);
    navigateKioskScreen("navigation");
  };

  return (
    <div
      data-kiosk={currentScreen}
      lang={language}
      className={`min-h-screen flex flex-col kiosk-grid-bg text-slate-800 font-sans selection:bg-teal-200 ${
        language !== "en-IN" ? "indic-text" : ""
      }`}
    >
      {/* Skip to main content for keyboard users */}
      <a
        href="#kiosk-main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:px-4 focus:py-2.5 focus:rounded-[10px] focus:bg-[#0b4f4a] focus:text-white focus:font-bold focus:text-sm"
      >
        Skip to main content
      </a>

      {/* Kiosk Sticky Header */}
      <KioskHeader
        hospitalName={hospital.name}
        language={language}
        onLanguageChange={setLanguage}
        onEmergencyClick={() => setIsEmergencyOpen(true)}
        onHomeClick={() => {
          navigateKioskScreen("home");
          setSelectedDoctorForBooking(null);
          setInitialMapDestination(undefined);
        }}
      />

      {/* Main Screen Content View */}
      <main id="kiosk-main-content" className="flex-1 max-w-7xl w-full mx-auto p-4 sm:p-6 lg:p-8">
        {currentScreen === "home" && (
          <KioskHome
            hospital={hospital}
            language={language}
            onNavigateAction={(action) => {
              if (action === "doctors") navigateKioskScreen("doctors");
              if (action === "booking") navigateKioskScreen("booking");
              if (action === "navigation") navigateKioskScreen("navigation");
              if (action === "faqs") navigateKioskScreen("faqs");
              if (action === "queue") navigateKioskScreen("queue");
            }}
            onEmergencyClick={() => setIsEmergencyOpen(true)}
          />
        )}

        {currentScreen === "doctors" && (
          <DoctorDirectoryView
            doctors={doctors}
            departments={departments}
            language={language}
            onSelectDoctorToBook={handleSelectDoctorToBook}
            onBack={() => navigateKioskScreen("home")}
          />
        )}

        {currentScreen === "booking" && (
          <AppointmentBookingFlow
            doctors={doctors}
            initialDoctor={selectedDoctorForBooking}
            language={language}
            onBack={() => {
              setSelectedDoctorForBooking(null);
              navigateKioskScreen("home");
            }}
            onNavigateToClinic={handleNavigateToClinicOnMap}
          />
        )}

        {currentScreen === "navigation" && (
          <NavigationMapView
            locations={locations}
            initialDestinationName={initialMapDestination}
            language={language}
            onBack={() => {
              setInitialMapDestination(undefined);
              navigateKioskScreen("home");
            }}
          />
        )}

        {currentScreen === "faqs" && (
          <FaqView
            language={language}
            onBack={() => navigateKioskScreen("home")}
          />
        )}

        {currentScreen === "queue" && (
          <QueueStatusView
            language={language}
            onBack={() => navigateKioskScreen("home")}
          />
        )}
      </main>

      {/* Persistent Disclaimer Banner */}
      <footer className="w-full bg-white/80 border-t border-slate-200/80 py-3.5 px-4 text-center text-xs font-semibold text-slate-500 flex items-center justify-center gap-2">
        <ShieldCheck className="w-4 h-4 text-teal-700" />
        <span>{t.demoDisclaimer}</span>
      </footer>

      {/* Emergency Assistance Modal */}
      <EmergencyModal
        isOpen={isEmergencyOpen}
        onClose={() => setIsEmergencyOpen(false)}
        language={language}
      />

      {/* Inactivity Session Reset Modal */}
      <KioskInactivityModal
        isOpen={isInactivityOpen}
        language={language}
        onStayActive={() => {
          setIsInactivityOpen(false);
          resetIdleTimer();
        }}
        onTimeout={handleInactivityTimeout}
      />
    </div>
  );
}
