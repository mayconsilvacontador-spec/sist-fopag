"use client";

import { use } from "react";
import useSWR from "swr";

import { DigitacaoRemessa } from "@/components/del260/digitacao";
import { PageHeader } from "@/components/shared/page-header";
import { RequirePermission } from "@/components/shared/require-permission";
import { fetcher } from "@/lib/api";

export default function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const job = useSWR<{ title: string }>(`leitura/leituras/${id}`, fetcher);
  return (
    <RequirePermission module="concessao.leitura">
      <div className="space-y-3">
        <PageHeader title={`Remessa do TCE (digitação) — ${job.data?.title ?? ""}`}
          description="Preencha os dados na ordem do FATIMA. Ao lado de cada campo: o que é, por que o FATIMA pede e onde achar. No fim, gere os arquivos e o relatório do que falta."
          breadcrumb={[{ label: "Deliberação 260 (TCE-RJ)", href: "/deliberacao260" }, { label: job.data?.title ?? "Digitação" }]} />
        <DigitacaoRemessa jobId={id} />
      </div>
    </RequirePermission>
  );
}
