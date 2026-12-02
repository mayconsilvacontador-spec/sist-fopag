"use client";

import { AliquotasEditor } from "@/components/arrecadacao/aliquotas-editor";
import { PageHeader } from "@/components/shared/page-header";
import { RequirePermission } from "@/components/shared/require-permission";

export default function AliquotasPage() {
  return (
    <RequirePermission module="arrecadacao.aliquotas">
      <PageHeader title="Alíquotas de contribuição"
        description="Alíquotas do servidor e patronal com vigência. São usadas na folha, na arrecadação e no controle da contribuição de cada servidor."
        breadcrumb={[{ label: "Arrecadação" }, { label: "Alíquotas" }]} />
      <AliquotasEditor />
    </RequirePermission>
  );
}
