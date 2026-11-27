import type { ReactNode } from "react";

import { StaffWorkspace } from "../staff-workspace";

export default function StaffWorkflowsLayout({
  children,
}: {
  children: ReactNode;
}) {
  return <StaffWorkspace>{children}</StaffWorkspace>;
}
