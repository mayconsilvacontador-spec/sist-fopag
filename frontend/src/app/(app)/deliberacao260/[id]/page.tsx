"use client";

import { use } from "react";

import { Del260Wizard } from "@/components/del260/wizard";
import { RequirePermission } from "@/components/shared/require-permission";

export default function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return <RequirePermission module="concessao.tce"><Del260Wizard id={id} /></RequirePermission>;
}
