"use client";

import { useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  ChevronDown,
  ChevronUp,
  FileText,
  HelpCircle,
  PhoneCall,
  Search,
} from "lucide-react";
import { TRANSLATIONS } from "@/lib/i18n";
import { MOCK_FAQS } from "@/lib/mock-data";
import { animatePageEntrance } from "@/lib/motion";
import { type VoiceLanguage } from "@/lib/voice";

interface FaqViewProps {
  language: VoiceLanguage;
  onBack: () => void;
}

export function FaqView({ language, onBack }: FaqViewProps) {
  const t = TRANSLATIONS[language];
  const containerRef = useRef<HTMLDivElement>(null);
  const [activeFaqId, setActiveFaqId] = useState<string>(MOCK_FAQS[0].id);
  const [searchQuery, setSearchQuery] = useState("");

  useEffect(() => {
    if (containerRef.current) {
      animatePageEntrance(containerRef.current);
    }
  }, []);

  const filteredFaqs = MOCK_FAQS.filter(
    (f) =>
      f.question.toLowerCase().includes(searchQuery.toLowerCase()) ||
      f.answer.toLowerCase().includes(searchQuery.toLowerCase()) ||
      f.category.toLowerCase().includes(searchQuery.toLowerCase()),
  );

  return (
    <section ref={containerRef} className="space-y-6 animate-in fade-in duration-200">
      {/* Top Header & Back */}
      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 border-b border-slate-200/80 pb-4">
        <div>
          <button
            onClick={onBack}
            className="inline-flex items-center gap-2 text-sm font-bold text-teal-800 hover:text-teal-950 mb-2 transition-colors py-1.5 px-3 -ml-2 rounded-xl hover:bg-teal-50"
          >
            <ArrowLeft className="w-4 h-4" />
            <span>{t.backToHome}</span>
          </button>
          <h1 className="text-3xl font-black text-slate-900 tracking-tight">{t.faqsTitle}</h1>
          <p className="text-base text-slate-600 mt-1">{t.faqsSubtitle}</p>
        </div>

        {/* Search */}
        <div className="w-full sm:w-80 relative">
          <label htmlFor="faq-search-input" className="sr-only">
            Search hospital knowledge
          </label>
          <Search className="w-4 h-4 absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-400" aria-hidden="true" />
          <input
            id="faq-search-input"
            type="search"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search hospital knowledge…"
            className="w-full pl-10 pr-4 py-3 rounded-xl border border-slate-300 bg-white text-slate-800 font-medium placeholder-slate-400 focus:outline-hidden focus:ring-2 focus:ring-teal-600 min-h-[50px]"
          />
        </div>
      </div>

      {/* Suggested Question Chips */}
      <div>
        <span className="text-xs font-bold uppercase tracking-wider text-slate-500 block mb-2">
          {t.popularQuestions}
        </span>
        <div className="flex flex-wrap gap-2">
          {MOCK_FAQS.map((faq) => (
            <button
              key={faq.id}
              onClick={() => setActiveFaqId(faq.id)}
              className={`px-4 py-2.5 rounded-full text-xs sm:text-sm font-bold transition-all text-left min-h-[44px] ${
                activeFaqId === faq.id
                  ? "bg-teal-800 text-white shadow-xs"
                  : "bg-slate-100 text-slate-700 hover:bg-slate-200"
              }`}
            >
              {faq.question}
            </button>
          ))}
        </div>
      </div>

      {/* FAQ Accordion List */}
      <div className="space-y-3.5 max-w-4xl">
        {filteredFaqs.map((faq) => {
          const isOpen = activeFaqId === faq.id;
          return (
            <article
              key={faq.id}
              className={`rounded-2xl border transition-all overflow-hidden ${
                isOpen
                  ? "bg-white border-teal-400/80 shadow-md ring-1 ring-teal-200"
                  : "bg-white border-slate-200/90 hover:border-slate-300 shadow-2xs"
              }`}
            >
              <button
                onClick={() => setActiveFaqId(isOpen ? "" : faq.id)}
                className="w-full flex items-center justify-between p-5 text-left font-bold text-lg text-slate-900 min-h-[64px]"
                aria-expanded={isOpen}
              >
                <div className="flex items-center gap-3">
                  <HelpCircle className="w-5 h-5 text-teal-700 shrink-0" />
                  <span>{faq.question}</span>
                </div>
                {isOpen ? (
                  <ChevronUp className="w-5 h-5 text-teal-800 shrink-0" />
                ) : (
                  <ChevronDown className="w-5 h-5 text-slate-400 shrink-0" />
                )}
              </button>

              {isOpen && (
                <div className="px-6 pb-6 pt-2 border-t border-slate-100 space-y-4">
                  <p className="text-base text-slate-700 leading-relaxed font-medium">
                    {faq.answer}
                  </p>
                  <div className="flex flex-wrap items-center gap-4 text-xs font-semibold text-slate-500 pt-2">
                    <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-md bg-teal-50 text-teal-800 border border-teal-200/80">
                      <FileText className="w-3.5 h-3.5 text-teal-700" />
                      <span>
                        {t.sourceLabel}: {faq.source}
                      </span>
                    </span>
                    <span className="text-slate-400">Category: {faq.category}</span>
                  </div>
                </div>
              )}
            </article>
          );
        })}
      </div>

      {/* Human Assistance Fallback Card */}
      <div className="p-6 rounded-2xl bg-teal-50/70 border border-teal-200/80 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 max-w-4xl">
        <div className="flex items-start gap-3.5">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-teal-800 text-white shrink-0">
            <PhoneCall className="w-5 h-5" />
          </div>
          <div>
            <h3 className="text-base font-bold text-teal-950">
              {t.needHumanHelp}
            </h3>
            <p className="text-sm text-slate-700 mt-0.5">{t.askReception}</p>
          </div>
        </div>
        <div className="px-4 py-2 rounded-xl bg-white border border-teal-300 text-teal-900 text-xs font-bold uppercase tracking-wider font-mono">
          Desk Extension: 101
        </div>
      </div>
    </section>
  );
}
