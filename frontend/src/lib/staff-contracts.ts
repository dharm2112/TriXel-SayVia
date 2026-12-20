export type PatientGender =
  | "female"
  | "male"
  | "non_binary"
  | "other"
  | "prefer_not_to_say";

export type PatientSummary = {
  patient_id: string;
  full_name: string;
  date_of_birth: string | null;
  masked_mobile_number: string;
  status: "active" | "inactive";
  identity_verification_status?: string;
  medical_record_number?: string | null;
  created_at: string;
};

export type PatientAppointmentHistory = {
  appointment_id: string;
  department_name: string;
  doctor_name: string;
  starts_at: string;
  ends_at: string;
  status: AppointmentStatus;
};

export type PatientProfile = {
  patient_id: string;
  full_name: string;
  date_of_birth: string | null;
  gender: PatientGender;
  mobile_number: string;
  email: string | null;
  address: string | null;
  emergency_contact_name: string | null;
  emergency_contact_mobile: string | null;
  status: "active" | "inactive";
  identity_verification_status?: string;
  medical_record_number?: string | null;
  created_at: string;
  appointments: PatientAppointmentHistory[];
};

export type AppointmentStatus =
  | "scheduled"
  | "confirmed"
  | "cancelled"
  | "completed"
  | "no_show";

export type Appointment = {
  appointment_id: string;
  patient_id: string;
  patient_name: string;
  department_id: string;
  department_name: string;
  doctor_id: string;
  doctor_name: string;
  slot_id: string;
  starts_at: string;
  ends_at: string;
  status: AppointmentStatus;
  created_at: string;
};

export type DepartmentOption = {
  department_id: string;
  name: string;
};

export type DoctorOption = {
  doctor_id: string;
  department_id: string;
  department_name: string;
  display_name: string;
  specialty: string;
};

export type AppointmentOptions = {
  departments: DepartmentOption[];
  doctors: DoctorOption[];
};

export type AppointmentSlot = {
  slot_id: string;
  doctor_id: string;
  doctor_name: string;
  department_id: string;
  department_name: string;
  starts_at: string;
  ends_at: string;
  is_demo_schedule: boolean;
};
