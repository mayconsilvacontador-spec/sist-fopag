"use client";

import { RppsConfig } from "@/components/del260/rpps-config";
import { RequirePermission } from "@/components/shared/require-permission";

export default function Page() {
  return <RequirePermission module="concessao.rpps_config"><RppsConfig /></RequirePermission>;
}
