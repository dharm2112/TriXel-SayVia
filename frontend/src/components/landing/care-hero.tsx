import Image from "next/image";
import Link from "next/link";
import { ArrowUpRight, CalendarDays, AudioLines, MapPin, Stethoscope, MessagesSquare, ClipboardList } from "lucide-react";

const tasks = [
  { label: "Find a doctor", icon: Stethoscope, href: "/kiosk?view=doctors", detail: "Browse specialties" },
  { label: "Check the queue", icon: ClipboardList, href: "/kiosk?view=queue", detail: "See who's being called" },
  { label: "Get directions", icon: MapPin, href: "/kiosk?view=navigation", detail: "Find a department" },
  { label: "Hospital FAQs", icon: MessagesSquare, href: "/kiosk?view=faqs", detail: "Plan your visit" },
];

export function CareHero() {
  return (
    <section id="home" className="care-hero">
      <div className="care-inner">
        <div className="care-intro">
          <p className="hero-stagger care-kicker"><AudioLines size={19}/> Voice-guided hospital care</p>
          <h1 className="hero-stagger">Your visit,<br/><em>in your words.</em></h1>
          <p className="hero-stagger care-lead">Book a visit, follow your turn or find your way around the hospital. Speak to SayVia or type a question.</p>
          <div className="hero-stagger care-actions">
            <Link href="/kiosk?view=booking"><CalendarDays size={19}/>Book a visit</Link>
            <Link href="/track">Track my visit<ArrowUpRight size={18}/></Link>
          </div>
          <p className="hero-stagger care-langs"><span>English</span><span lang="hi">हिन्दी</span><span lang="gu">ગુજરાતી</span></p>
        </div>
        <div className="hero-media-reveal care-art">
          <svg className="care-orbit" viewBox="0 0 540 470" fill="none" aria-hidden="true">
            {Array.from({length: 9}, (_, i) => <ellipse key={i} cx="270" cy="235" rx={278+i*6} ry={160+i*9} transform={`rotate(${-32+i},270,235)`} stroke="currentColor" opacity={1-i*.09}/>)}
          </svg>
          <div className="care-photo">
            <Image src="/images/doctor-hero.jpg" alt="A physician in the hospital" fill priority sizes="(min-width: 1024px) 480px, 90vw"/>
          </div>
          <Link className="hero-float-card care-call" href="/assistant">
            <span className="care-mic"><AudioLines size={26}/></span>
            <span>Talk to SayVia<small>Open voice assistant</small></span>
            <ArrowUpRight size={19}/>
          </Link>
          <span className="care-cross" aria-hidden="true"><i/><i/><i/><i/></span>
        </div>
      </div>
      <nav aria-label="Patient shortcuts" className="care-quick">
        {tasks.map(({label,href,icon:Icon,detail}) => <Link key={href} href={href}>
          <span><Icon size={23} strokeWidth={1.8}/></span>
          <div>{label}<small>{detail}</small></div><ArrowUpRight size={17}/>
        </Link>)}
      </nav>
    </section>
  );
}
