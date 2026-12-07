"use client";

import { NewTypedRemessa } from "@/components/del260/wizard";
import { RequirePermission } from "@/components/shared/require-permission";

export default function Page() {
  return <RequirePermission module="concessao.leitura"><NewTypedRemessa /></RequirePermission>;
}
