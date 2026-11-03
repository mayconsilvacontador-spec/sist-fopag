"use client";

import { Del260List } from "@/components/del260/wizard";
import { RequirePermission } from "@/components/shared/require-permission";

export default function Page() {
  return <RequirePermission module="concessao.tce"><Del260List /></RequirePermission>;
}
