"use client";

import { use } from "react";

import { Del260Reading } from "@/components/del260/wizard";
import { RequirePermission } from "@/components/shared/require-permission";

export default function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return <RequirePermission module="concessao.leitura"><Del260Reading jobId={id} /></RequirePermission>;
}
