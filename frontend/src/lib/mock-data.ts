import { type Department, type Doctor, type Location, type NavigationRoute } from "./directory";
import { type HospitalInfo } from "./hospital-info";
import { type AppointmentSlot } from "./staff-contracts";

export const MOCK_HOSPITAL_INFO: HospitalInfo = {
  hospital_id: "e4a2c560-1e5b-42f3-a170-13a83000b001",
  name: "VoiceCare General Hospital & Medical Institute",
  address: "Sector 14, Knowledge Corridor, Gandhinagar, Gujarat 382010",
  phone: "+91 (0) 79 5550 0100",
  opening_hours: "24/7 Emergency & Inpatient · OPD: Mon–Sat, 8:00 AM – 8:00 PM",
  timezone: "Asia/Kolkata",
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-11-28T00:00:00Z",
};

export const MOCK_DEPARTMENTS: Department[] = [
  {
    department_id: "d1010000-0000-0000-0000-000000000001",
    name: "General Medicine & Health",
    description: "Primary adult outpatient care, chronic condition monitoring, and preventative wellness.",
  },
  {
    department_id: "d1020000-0000-0000-0000-000000000002",
    name: "Cardiology",
    description: "Cardiac diagnosis, ECG, Echocardiography, hypertension and preventative heart care.",
  },
  {
    department_id: "d1030000-0000-0000-0000-000000000003",
    name: "Orthopedics & Joint Care",
    description: "Bone fractures, joint pain, spine care, and rehabilitative physical medicine.",
  },
  {
    department_id: "d1040000-0000-0000-0000-000000000004",
    name: "Pediatrics & Child Health",
    description: "Newborn check-ups, pediatric immunizations, childhood infections, and adolescent care.",
  },
  {
    department_id: "d1050000-0000-0000-0000-000000000005",
    name: "Radiology & Diagnostics",
    description: "Digital X-Ray, Ultrasound, CT Scanning, and certified diagnostic imaging reports.",
  },
  {
    department_id: "d1060000-0000-0000-0000-000000000006",
    name: "Ear, Nose & Throat (ENT)",
    description: "Hearing assessments, sinus management, throat infections, and allergy clinics.",
  },
];

export const MOCK_DOCTORS: Doctor[] = [
  {
    doctor_id: "c1010000-0000-0000-0000-000000000001",
    department_id: "d1010000-0000-0000-0000-000000000001",
    department_name: "General Medicine & Health",
    display_name: "Dr. Ananya Sharma, MD",
    specialty: "Internal Medicine & Diabetic Care",
    profile_summary:
      "Senior consultant physician with 14 years clinical experience managing diabetes, hypertension, and general medical illnesses.",
  },
  {
    doctor_id: "c1020000-0000-0000-0000-000000000002",
    department_id: "d1020000-0000-0000-0000-000000000002",
    department_name: "Cardiology",
    display_name: "Dr. Rajesh K. Patel, DM",
    specialty: "Interventional & Preventative Cardiology",
    profile_summary:
      "Specialist in coronary artery management, non-invasive cardiac evaluation, and long-term lipid management.",
  },
  {
    doctor_id: "c1030000-0000-0000-0000-000000000003",
    department_id: "d1030000-0000-0000-0000-000000000003",
    department_name: "Orthopedics & Joint Care",
    display_name: "Dr. Vikram Sengupta, MS",
    specialty: "Orthopedic Surgeon & Arthroscopy",
    profile_summary:
      "Expert in joint reconstruction, sports injury rehabilitation, fracture reduction, and degenerative arthritis care.",
  },
  {
    doctor_id: "c1040000-0000-0000-0000-000000000004",
    department_id: "d1040000-0000-0000-0000-000000000004",
    department_name: "Pediatrics & Child Health",
    display_name: "Dr. Meera Trivedi, MD (Ped)",
    specialty: "Consultant Pediatrician",
    profile_summary:
      "Dedicated child health specialist focusing on newborn wellness, pediatric developmental milestones, and routine vaccinations.",
  },
  {
    doctor_id: "c1050000-0000-0000-0000-000000000005",
    department_id: "d1060000-0000-0000-0000-000000000006",
    department_name: "Ear, Nose & Throat (ENT)",
    display_name: "Dr. Harish Vyas, MS (ENT)",
    specialty: "Otolaryngologist & Head-Neck Specialist",
    profile_summary:
      "Clinical expert in allergy rhinitis, endoscopic sinus evaluations, balance disorders, and vocal care.",
  },
];

export const MOCK_LOCATIONS: Location[] = [
  {
    location_id: "f1010000-0000-0000-0000-000000000001",
    floor_name: "Ground Floor",
    name: "Main Entrance & Kiosk",
    kind: "entrance",
    x: 100,
    y: 450,
  },
  {
    location_id: "f1020000-0000-0000-0000-000000000002",
    floor_name: "Ground Floor",
    name: "Reception & Registration Desk",
    kind: "desk",
    x: 250,
    y: 350,
  },
  {
    location_id: "f1030000-0000-0000-0000-000000000003",
    floor_name: "Ground Floor",
    name: "OPD Waiting Lounge & Clinics",
    kind: "clinic",
    x: 450,
    y: 200,
  },
  {
    location_id: "f1040000-0000-0000-0000-000000000004",
    floor_name: "Ground Floor",
    name: "Cardiology Center (Room 102)",
    kind: "clinic",
    x: 620,
    y: 180,
  },
  {
    location_id: "f1050000-0000-0000-0000-000000000005",
    floor_name: "Ground Floor",
    name: "Radiology & Ultrasound Lab",
    kind: "lab",
    x: 600,
    y: 360,
  },
  {
    location_id: "f1060000-0000-0000-0000-000000000006",
    floor_name: "Ground Floor",
    name: "Pharmacy & Medication Dispense",
    kind: "pharmacy",
    x: 350,
    y: 460,
  },
  {
    location_id: "f1070000-0000-0000-0000-000000000007",
    floor_name: "Ground Floor",
    name: "Elevator Bank A (Wheelchair Accessible)",
    kind: "elevator",
    x: 420,
    y: 320,
  },
  {
    location_id: "f1080000-0000-0000-0000-000000000008",
    floor_name: "Ground Floor",
    name: "Emergency Wing & Trauma Bay",
    kind: "emergency",
    x: 800,
    y: 480,
  },
];

export const MOCK_FAQS = [
  {
    id: "faq-1",
    question: "What are the outpatient visiting and consultation hours?",
    answer:
      "Outpatient departments are open Monday through Saturday from 8:00 AM to 8:00 PM. Specialist consultation times vary by department. The Emergency & Trauma Wing operates 24/7.",
    source: "Hospital Operational Policy v2.4 (Section 3.1)",
    category: "Hours & Schedule",
  },
  {
    id: "faq-2",
    question: "How do I collect prescription medications after consultation?",
    answer:
      "Proceed to the Central Pharmacy on the Ground Floor (West Wing). Present your consultation slip or booking reference. Medications and instructions are dispensed directly by certified pharmacists.",
    source: "Patient Flow Manual (Section 4.2)",
    category: "Pharmacy",
  },
  {
    id: "faq-3",
    question: "Is wheelchair and mobility assistance available at the entrance?",
    answer:
      "Yes. Wheelchair assistance and patient escorts are stationed at the Main Entrance 24/7. Simply request the staff attendant at the entrance or press the Help button on this kiosk.",
    source: "Accessibility & Patient Transport Charter",
    category: "Accessibility",
  },
  {
    id: "faq-4",
    question: "Where do I report for blood tests and ultrasound imaging?",
    answer:
      "Blood collection (phlebotomy) and digital imaging are located in the Radiology & Diagnostic Wing on the Ground Floor, Room 108. Fasting tests should be completed before 10:30 AM.",
    source: "Diagnostic Services Directive 2026",
    category: "Diagnostics",
  },
  {
    id: "faq-5",
    question: "Can I cancel or reschedule my booked appointment?",
    answer:
      "Appointments can be rescheduled or cancelled at any time through this kiosk or by visiting the Reception counter. There is no penalty fee for cancellation.",
    source: "Outpatient Appointment Standards",
    category: "Appointments",
  },
];

export function getMockSlots(doctorId: string, dateStr: string): AppointmentSlot[] {
  const times = [
    { start: "09:00", end: "09:30" },
    { start: "09:30", end: "10:00" },
    { start: "10:15", end: "10:45" },
    { start: "11:00", end: "11:30" },
    { start: "11:30", end: "12:00" },
    { start: "14:00", end: "14:30" },
    { start: "15:00", end: "15:30" },
    { start: "16:00", end: "16:30" },
  ];

  const doc = MOCK_DOCTORS.find((d) => d.doctor_id === doctorId) ?? MOCK_DOCTORS[0];

  return times.map((t, idx) => ({
    slot_id: `slot-${doctorId.slice(0, 8)}-${dateStr}-${idx}`,
    doctor_id: doc.doctor_id,
    doctor_name: doc.display_name,
    department_id: doc.department_id,
    department_name: doc.department_name,
    starts_at: `${dateStr}T${t.start}:00Z`,
    ends_at: `${dateStr}T${t.end}:00Z`,
    is_demo_schedule: true,
  }));
}

export function computeMockRoute(
  originId: string,
  destinationId: string,
  accessibleOnly: boolean,
): NavigationRoute {
  const origin = MOCK_LOCATIONS.find((l) => l.location_id === originId) ?? MOCK_LOCATIONS[0];
  const dest = MOCK_LOCATIONS.find((l) => l.location_id === destinationId) ?? MOCK_LOCATIONS[2];

  const dx = dest.x - origin.x;
  const dy = dest.y - origin.y;
  const directDistance = Math.round(Math.sqrt(dx * dx + dy * dy) * 0.15) + 15;

  const steps = [
    {
      location_id: origin.location_id,
      location_name: `Start at ${origin.name}`,
      floor_name: "Ground Floor",
      distance_from_previous_meters: 0,
    },
  ];

  if (accessibleOnly) {
    const elevator = MOCK_LOCATIONS.find((l) => l.kind === "elevator") ?? MOCK_LOCATIONS[6];
    steps.push({
      location_id: elevator.location_id,
      location_name: `Follow level accessibility ramp toward ${elevator.name}`,
      floor_name: "Ground Floor",
      distance_from_previous_meters: Math.round(directDistance * 0.4),
    });
  } else {
    const reception = MOCK_LOCATIONS.find((l) => l.kind === "desk") ?? MOCK_LOCATIONS[1];
    steps.push({
      location_id: reception.location_id,
      location_name: `Walk straight along central corridor past ${reception.name}`,
      floor_name: "Ground Floor",
      distance_from_previous_meters: Math.round(directDistance * 0.45),
    });
  }

  steps.push({
    location_id: dest.location_id,
    location_name: `Arrive at ${dest.name}`,
    floor_name: "Ground Floor",
    distance_from_previous_meters: Math.round(directDistance * 0.55),
  });

  return {
    steps,
    total_distance_meters: directDistance,
    accessible_only: accessibleOnly,
  };
}
