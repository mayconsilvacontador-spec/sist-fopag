"use client";

/** Diferenças de benefício com efeito retroativo (decisão judicial, TCE, revisão): simula mês a mês e grava. */
import { useState } from "react";
import useSWR from "swr";
import { toast } from "sonner";
import { Calculator, Save, XCircle } from "lucide-react";

import { BenefitPicker } from "@/components/folha/benefit-picker";
import { useSession } from "@/components/providers/session-provider";
import { ErrorState, LoadingRows } from "@/components/shared/data-states";
import { FormField } from "@/components/shared/form-field";
import { PageHeader } from "@/components/shared/page-header";
import { Pagination } from "@/components/shared/pagination";
import { ProcessPicker } from "@/components/shared/process-picker";
import { RequirePermission } from "@/components/shared/require-permission";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Select, Textarea } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { api, fetcher, qs, type Paginated } from "@/lib/api";
import { formatCurrency } from "@/lib/format";
import type { BenefitRow } from "@/lib/types";

type Month = { competencia: string; tipo: string; fonte: string; dias: number; pago: string; devido: string; diferenca: string; contribuicao: string };
type Sim = { inicio: string; fim: string; meses: Month[]; total: string; contribuicao: string; incluir_em: string; avisos: string[] };
type Diff = { id: string; beneficiario: string; origem_display: string; processo: string; motivo: string; inicio: string; fim: string; valor_novo: string; total: string; incluir_em: string; situacao: string; situacao_display: string; folha: string };
const ST: Record<string, "warning" | "success" | "neutral"> = { PENDENTE: "warning", PAGA: "success", CANCELADA: "neutral" };
const comp = (c: string) => (c.endsWith("-13") ? `13º/${c.slice(0, 4)}` : `${c.slice(5)}/${c.slice(0, 4)}`);

export function BenefitDifferencesPage() {
  return <RequirePermission module="folha.retroativos"><Differences /></RequirePermission>;
}

function Differences() {
  const { can } = useSession();
  const [page, setPage] = useState(1);
  const list = useSWR<Paginated<Diff>>(`folha/diferencas-beneficio${qs({ page })}`, fetcher);
  const [benefit, setBenefit] = useState<BenefitRow | null>(null);
  const [f, setF] = useState({ valor_novo: "", inicio: "", fim: "", valor_anterior: "", origem: "JUDICIAL", motivo: "" });
  const [processo, setProcesso] = useState<string | null>(null);
  const [sim, setSim] = useState<Sim | null>(null);
  const [busy, setBusy] = useState(false);
  const body = () => ({ beneficio: benefit?.id, ...f, processo });
  const simular = async () => {
    setBusy(true);
    try { setSim(await api<Sim>("folha/diferencas-beneficio/simular", { method: "POST", body: body() })); }
    catch (e) { toast.error((e as Error).message); setSim(null); } finally { setBusy(false); }
  };
  const gravar = async () => {
    setBusy(true);
    try {
      const d = await api<Diff>("folha/diferencas-beneficio", { method: "POST", body: body() });
      toast.success(`Diferenças gravadas: entram na folha de ${d.incluir_em}.`);
      setSim(null); setBenefit(null); setProcesso(null); setF({ ...f, valor_novo: "", inicio: "", fim: "", valor_anterior: "", motivo: "" });
      list.mutate();
    } catch (e) { toast.error((e as Error).message); } finally { setBusy(false); }
  };
  const cancelar = async (d: Diff) => {
    const j = window.prompt("Justificativa do cancelamento (mínimo 10 caracteres):");
    if (!j) return;
    try { await api(`folha/diferencas-beneficio/${d.id}/cancelar`, { method: "POST", body: { justification: j } }); list.mutate(); toast.success("Cancelada."); }
    catch (e) { toast.error((e as Error).message); }
  };
  const set = (k: keyof typeof f, v: string) => { setF((x) => ({ ...x, [k]: v })); setSim(null); };
  return (
    <>
      <PageHeader title="Diferenças por decisão judicial, TCE ou revisão"
        description="Quando o valor muda com efeito em meses já pagos: o sistema compara o que foi pago com o devido, mês a mês (e o 13º), e inclui o total na próxima folha aberta — ano corrente no mês, anos anteriores como RRA; redução vira reposição ao erário. Vale também para benefício importado."
        breadcrumb={[{ label: "Folha de Pagamento" }, { label: "Aposentados e pensionistas" }, { label: "Diferenças" }]} />
      {can("folha.retroativos", "calcular") && (
        <Card className="mb-4">
          <CardHeader><CardTitle>Calcular diferenças</CardTitle></CardHeader>
          <CardContent className="grid gap-3 text-xs md:grid-cols-3">
            <div className="md:col-span-3"><div className="mb-1 font-medium">Benefício</div><BenefitPicker value={benefit} onChange={(b) => { setBenefit(b); setSim(null); }} /></div>
            <FormField label="Origem"><Select value={f.origem} onChange={(e) => set("origem", e.target.value)}>
              <option value="JUDICIAL">Decisão judicial</option><option value="TCE">Determinação do TCE</option><option value="REVISAO">Revisão administrativa</option><option value="OUTRA">Outra</option></Select></FormField>
            <FormField label="Novo valor mensal (R$)" required><Input inputMode="decimal" value={f.valor_novo} placeholder="0,00" onChange={(e) => set("valor_novo", e.target.value)} /></FormField>
            <FormField label="Desde a competência" required><Input type="month" value={f.inicio} onChange={(e) => set("inicio", e.target.value)} /></FormField>
            <FormField label="Até a competência" hint="Em branco = até a última folha fechada"><Input type="month" value={f.fim} onChange={(e) => set("fim", e.target.value)} /></FormField>
            <FormField label="Valor pago pelo sistema anterior (R$)" hint="Para os meses antes da primeira folha do SIST" className="md:col-span-2"><Input inputMode="decimal" value={f.valor_anterior} onChange={(e) => set("valor_anterior", e.target.value)} /></FormField>
            <FormField label="Processo do Protocolo (decisão anexada)" required className="md:col-span-3"><ProcessPicker value={processo} onChange={setProcesso} /></FormField>
            <FormField label="Motivo / fundamento" required className="md:col-span-3"><Textarea value={f.motivo} placeholder="Ex.: Sentença nº ... — recálculo dos proventos" onChange={(e) => set("motivo", e.target.value)} /></FormField>
            <div className="flex gap-2 md:col-span-3">
              <Button variant="outline" onClick={simular} disabled={busy || !benefit}><Calculator /> Simular</Button>
              {sim && can("folha.retroativos", "incluir") && <Button onClick={gravar} disabled={busy || !processo}><Save /> Gravar diferenças</Button>}
            </div>
            {sim && (
              <div className="space-y-2 md:col-span-3">
                <div className="text-sm">Total: <b className={Number(sim.total) < 0 ? "text-critical" : ""}>{formatCurrency(sim.total)}</b>
                  {Number(sim.total) < 0 && " (reposição ao erário)"} · contribuição sobre as diferenças {formatCurrency(sim.contribuicao)} · entra na folha de <b>{sim.incluir_em}</b></div>
                {sim.avisos.map((a, i) => <div key={i} className="rounded border border-warning-border bg-warning-soft px-2 py-1">{a}</div>)}
                <div className="max-h-72 overflow-y-auto rounded border thin-scroll">
                  <Table>
                    <TableHeader><TableRow><TableHead>Competência</TableHead><TableHead>Origem do pago</TableHead><TableHead className="text-right">Pago</TableHead><TableHead className="text-right">Devido</TableHead><TableHead className="text-right">Diferença</TableHead><TableHead className="text-right">Contribuição</TableHead></TableRow></TableHeader>
                    <TableBody>{sim.meses.map((m) => (
                      <TableRow key={m.competencia}><TableCell>{comp(m.competencia)}</TableCell><TableCell>{m.fonte}</TableCell>
                        <TableCell className="text-right tabular">{formatCurrency(m.pago)}</TableCell><TableCell className="text-right tabular">{formatCurrency(m.devido)}</TableCell>
                        <TableCell className="text-right tabular font-medium">{formatCurrency(m.diferenca)}</TableCell><TableCell className="text-right tabular">{formatCurrency(m.contribuicao)}</TableCell></TableRow>))}
                    </TableBody>
                  </Table>
                </div>
              </div>
            )}
          </CardContent>
        </Card>
      )}
      <Card>
        {list.error && <div className="p-4"><ErrorState error={list.error} /></div>}
        <Table>
          <TableHeader><TableRow><TableHead>Beneficiário</TableHead><TableHead>Origem / processo</TableHead><TableHead>Período</TableHead><TableHead className="text-right">Total</TableHead><TableHead>Folha</TableHead><TableHead>Situação</TableHead><TableHead className="w-10" /></TableRow></TableHeader>
          <TableBody>
            {list.isLoading && !list.data && <LoadingRows cols={7} />}
            {list.data?.results.map((d) => (
              <TableRow key={d.id}>
                <TableCell className="font-medium">{d.beneficiario}<div className="text-2xs text-muted-foreground">novo valor {formatCurrency(d.valor_novo)}</div></TableCell>
                <TableCell className="text-xs">{d.origem_display}<div className="text-2xs text-muted-foreground">{d.processo && `processo ${d.processo}`}</div></TableCell>
                <TableCell className="text-xs">{d.inicio} a {d.fim}</TableCell>
                <TableCell className="text-right tabular">{formatCurrency(d.total)}</TableCell>
                <TableCell className="text-xs">{d.folha || `a partir de ${d.incluir_em}`}</TableCell>
                <TableCell><Badge variant={ST[d.situacao]}>{d.situacao_display}</Badge></TableCell>
                <TableCell>{d.situacao === "PENDENTE" && can("folha.retroativos", "excluir") && <Button size="icon" variant="ghost" title="Cancelar" onClick={() => cancelar(d)}><XCircle className="text-destructive" /></Button>}</TableCell>
              </TableRow>
            ))}
            {list.data?.results.length === 0 && <TableRow><TableCell colSpan={7} className="py-6 text-center text-sm text-muted-foreground">Nenhuma diferença lançada.</TableCell></TableRow>}
          </TableBody>
        </Table>
        {list.data && <Pagination page={list.data.page} numPages={list.data.num_pages} count={list.data.count} onChange={setPage} />}
      </Card>
    </>
  );
}
