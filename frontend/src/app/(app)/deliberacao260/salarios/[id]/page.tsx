"use client";

import { use } from "react";

import { SalaryOnly } from "@/components/leitura/remessa";
import { PageHeader } from "@/components/shared/page-header";
import { RequirePermission } from "@/components/shared/require-permission";

export default function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return (
    <RequirePermission module="concessao.leitura">
      <div className="space-y-3">
        <PageHeader title="Salários de contribuição (fichas financeiras)" description="O sistema lê as fichas, monta a grade ano × mês igual ao passo 4 do FATIMA e gera o SalContr.txt. Clique num valor para ver a página de onde veio."
          breadcrumb={[{ label: "Deliberação 260 (TCE-RJ)", href: "/deliberacao260" }, { label: "Salários de contribuição" }]} />
        <SalaryOnly jobId={id} />
      </div>
    </RequirePermission>
  );
}
