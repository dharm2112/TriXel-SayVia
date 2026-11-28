import { StaffShell } from "@/components/staff/staff-shell";
import { StaffWorkspace } from "./staff-workspace";

export const dynamic = "force-dynamic";

export default function StaffPage() {
  return (
    <StaffWorkspace standalone={false}>
      <StaffShell />
    </StaffWorkspace>
  );
}
