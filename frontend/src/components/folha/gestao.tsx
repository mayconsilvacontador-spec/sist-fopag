"use client";

/**
 * Gestão da folha: relatório da folha processada (PDF por grupo e plano), reajuste em massa e simulação de impacto.
 * Os cálculos ficam no backend (`folha/relatorio_folha.py` e `folha/reajuste.py`).
 */
import { Fragment, useState } from "react";
import useSWR from "swr";
import { toast } from "sonner";
import { Calculator, Check, Download, FileText, Loader2, Printer, Trash2 } from "lucide-react";

import { ProcessPicker } from "@/components/shared/process-picker";
import { useSession } from "@/components/providers/session-provider";
import { FormField } from "@/components/shared/form-field";
import { PageHeader } from "@/components/shared/page-header";
import { RequirePermission } from "@/components/shared/require-permission";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { api, download, fetcher, qs } from "@/lib/api";
import { cn } from "@/lib/utils";

const GRUPOS = [["APOSENTADORIA", "Aposentadorias"], ["PENSAO", "Pensões"], ["ATIVOS", "Ativos"]] as const;
const PLANOS_BEN = [["FINANCEIRO", "Plano Financeiro"], ["PREVIDENCIARIO", "Plano Previdenciário"], ["COMPRA_VIDAS", "Plano Previdenciário — Compra de Vidas"]] as const;
const PLANOS_ATI = [["FINANCEIRO", "Plano Financeiro"], ["PREVIDENCIARIO", "Plano Previdenciário"], ["COMISSIONADOS", "Comissionados"], ["ESTAGIARIOS", "Estagiários"]] as const;
const brl = (v: string | number) => Number(v || 0).toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const now = new Date();
const lastMonth = `${now.getMonth() === 0 ? now.getFullYear() - 1 : now.getFullYear()}-${String(now.getMonth() === 0 ? 12 : now.getMonth()).padStart(2, "0")}`;

// ------------------------------------------------------------------ relatório da folha processada
type Resumo = {
  grupo_nome: string; plano_nome: string;
  rubricas: { codigo: string; descricao: string; ocorrencias: number; proventos: string; descontos: string }[];
  tipos: { titulo: string; ocorrencias: number; proventos: string; descontos: string; itens: { titulo: string; ocorrencias: number; proventos: string; descontos: string }[] }[];
  demonstrativo: Record<string, string | number>;
};

export function PayrollReportPage() {
  return <RequirePermission module="folha.relatorios"><PayrollReport /></RequirePermission>;
}

function PayrollReport() {
  const { can } = useSession();
  const [comp, setComp] = useState(lastMonth);
  const [grupo, setGrupo] = useState<string>("APOSENTADORIA");
  const [plano, setPlano] = useState("");
  const [busy, setBusy] = useState("");
  const [resumo, setResumo] = useState<Resumo | null>(null);
  const planos = grupo === "ATIVOS" ? PLANOS_ATI : PLANOS_BEN;
  const params = (p: string) => ({ ano: comp.slice(0, 4), mes: comp.slice(5, 7), grupo, plano: p });
  const pdf = async (p: string) => {
    setBusy(p || "todos");
    const label = planos.find(([k]) => k === p)?.[1] ?? "todos";
    try { await download(`folha/relatorio-folha${qs({ ...params(p), formato: "pdf" })}`, `Folha_${grupo}_${label}_${comp}.pdf`); }
    catch (e) { toast.error((e as Error).message); } finally { setBusy(""); }
  };
  const ver = async (p: string) => {
    setPlano(p);
    setResumo(null);
    setBusy("ver");
    try { setResumo(await api<Resumo>(`folha/relatorio-folha${qs(params(p))}`)); }
    catch (e) { toast.error((e as Error).message); } finally { setBusy(""); }
  };
  return (
    <>
      <PageHeader title="Relatório da folha processada" description="Folha analítica (por beneficiário/servidor e rubrica), resumo por rubrica, resumo por tipo de benefício e demonstrativo — separados por grupo e plano."
        breadcrumb={[{ label: "Folha de Pagamento" }, { label: "Relatório da folha" }]} />
      <Card>
        <CardContent className="space-y-3 p-4 text-sm">
          <div className="flex flex-wrap items-end gap-3">
            <FormField label="Competência"><Input type="month" className="w-44" value={comp} onChange={(e) => setComp(e.target.value)} /></FormField>
            <div className="flex rounded-md border p-0.5">
              {GRUPOS.map(([k, l]) => (
                <button key={k} type="button" onClick={() => { setGrupo(k); setPlano(""); setResumo(null); }}
                  className={cn("rounded px-3 py-1.5 text-xs", grupo === k ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:text-foreground")}>{l}</button>))}
            </div>
          </div>
          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
            {[["", "Todos os planos"] as const, ...planos].map(([k, l]) => (
              <div key={k} className="flex items-center justify-between gap-2 rounded-md border p-2">
                <span className="text-xs font-medium">{GRUPOS.find(([g]) => g === grupo)?.[1]} — {l}</span>
                <div className="flex gap-1">
                  <Button size="sm" variant="ghost" className="h-7" title="Ver os resumos na tela" onClick={() => ver(k)}>Ver</Button>
                  {can("folha.relatorios", "exportar") && <Button size="sm" className="h-7" disabled={!!busy} onClick={() => pdf(k)}>
                    {busy === (k || "todos") ? <Loader2 className="animate-spin" /> : <Download />} PDF</Button>}
                </div>
              </div>))}
          </div>
          <p className="text-xs text-muted-foreground">O PDF traz a folha analítica completa (cada beneficiário/servidor com as rubricas) e, no fim, os resumos — no modelo da Folha Analítica (Processada). Só entram folhas já calculadas.
            {grupo === "ATIVOS" && " Ativos: efetivos pela massa do vínculo (Financeiro/Previdenciário); comissionados e estagiários pelo tipo de vínculo."}</p>
        </CardContent>
      </Card>
      {busy === "ver" && <Card className="mt-4"><CardContent className="p-4"><Loader2 className="animate-spin" /></CardContent></Card>}
      {resumo && (
        <Card className="mt-4">
          <CardHeader><CardTitle>{resumo.grupo_nome} — {resumo.plano_nome}</CardTitle></CardHeader>
          <CardContent className="grid gap-4 text-xs xl:grid-cols-2">
            <div>
              <div className="mb-1 font-semibold">Resumo por rubrica</div>
              <Table><TableHeader><TableRow><TableHead>Evento</TableHead><TableHead className="text-right">Ocorr.</TableHead><TableHead className="text-right">Proventos</TableHead><TableHead className="text-right">Descontos</TableHead></TableRow></TableHeader>
                <TableBody>{resumo.rubricas.map((r) => <TableRow key={r.codigo + r.descricao}><TableCell>{r.codigo} - {r.descricao}</TableCell><TableCell className="text-right">{r.ocorrencias}</TableCell><TableCell className="text-right">{brl(r.proventos)}</TableCell><TableCell className="text-right">{brl(r.descontos)}</TableCell></TableRow>)}
                  {resumo.rubricas.length === 0 && <TableRow><TableCell colSpan={4} className="text-muted-foreground">Nenhuma folha calculada nesta competência para este grupo/plano.</TableCell></TableRow>}</TableBody></Table>
            </div>
            <div className="space-y-3">
              <div>
                <div className="mb-1 font-semibold">{grupo === "ATIVOS" ? "Por órgão" : "Por tipo de benefício / paridade"}</div>
                <Table><TableBody>{resumo.tipos.map((t) => (
                  <Fragment key={t.titulo || "orgaos"}>{t.titulo && <TableRow className="font-semibold"><TableCell>{t.titulo}</TableCell><TableCell className="text-right">{t.ocorrencias}</TableCell><TableCell className="text-right">{brl(t.proventos)}</TableCell></TableRow>}
                    {t.itens.map((s) => <TableRow key={t.titulo + s.titulo}><TableCell className="pl-6">{s.titulo}</TableCell><TableCell className="text-right">{s.ocorrencias}</TableCell><TableCell className="text-right">{brl(s.proventos)}</TableCell></TableRow>)}</Fragment>))}</TableBody></Table>
              </div>
              <div>
                <div className="mb-1 font-semibold">Demonstrativo</div>
                <Table><TableBody>
                  <TableRow><TableCell>Pessoas</TableCell><TableCell className="text-right">{resumo.demonstrativo.pessoas}</TableCell></TableRow>
                  <TableRow><TableCell>Proventos</TableCell><TableCell className="text-right">{brl(resumo.demonstrativo.proventos)}</TableCell></TableRow>
                  <TableRow><TableCell>Descontos</TableCell><TableCell className="text-right">{brl(resumo.demonstrativo.descontos)}</TableCell></TableRow>
                  <TableRow><TableCell>Base de cálculo da contribuição (RPPS) — {resumo.demonstrativo.com_desconto} com desconto</TableCell><TableCell className="text-right">{brl(resumo.demonstrativo.base_rpps)}</TableCell></TableRow>
                  {grupo === "ATIVOS" && <TableRow><TableCell>Contribuição patronal (RPPS)</TableCell><TableCell className="text-right">{brl(resumo.demonstrativo.patronal)}</TableCell></TableRow>}
                </TableBody></Table>
              </div>
            </div>
          </CardContent>
        </Card>)}
    </>
  );
}

// ------------------------------------------------------------------ filtros comuns (público)
type Filtros = { publico: string[]; planos: string[]; paridade: string; cargo: string; classe: string };

function PublicoFilters({ f, set, onlyBenefits }: { f: Filtros; set: (f: Filtros) => void; onlyBenefits?: boolean }) {
  const toggle = (k: "publico" | "planos", v: string) => set({ ...f, [k]: f[k].includes(v) ? f[k].filter((x) => x !== v) : [...f[k], v] });
  const hasAtivos = f.publico.includes("ATIVOS");
  const planos = Array.from(new Map([...PLANOS_BEN, ...(hasAtivos ? PLANOS_ATI : [])].map(([k, l]) => [k, l])).entries());
  return (
    <div className="space-y-2 text-sm">
      <div className="flex flex-wrap items-center gap-3"><span className="font-medium">Quem:</span>
        {GRUPOS.filter(([k]) => !onlyBenefits || k !== "ATIVOS").map(([k, l]) => (
          <label key={k} className="flex items-center gap-1.5"><input type="checkbox" checked={f.publico.includes(k)} onChange={() => toggle("publico", k)} /> {l}</label>))}
      </div>
      <div className="flex flex-wrap items-center gap-3"><span className="font-medium">Planos:</span>
        {planos.map(([k, l]) => <label key={k} className="flex items-center gap-1.5"><input type="checkbox" checked={f.planos.includes(k)} onChange={() => toggle("planos", k)} /> {l}</label>)}
        <span className="text-xs text-muted-foreground">(nenhum marcado = todos)</span>
      </div>
      <div className="flex flex-wrap items-end gap-3">
        <FormField label="Paridade (aposentados e pensionistas)"><Select className="h-9 w-48" value={f.paridade} onChange={(e) => set({ ...f, paridade: e.target.value })}>
          <option value="">Com e sem paridade</option><option value="com">Só com paridade</option><option value="sem">Só sem paridade</option></Select></FormField>
        <FormField label="Cargo contém" hint="Ex.: PROFESSOR"><Input className="h-9 w-56" value={f.cargo} onChange={(e) => set({ ...f, cargo: e.target.value })} /></FormField>
        <FormField label="Classe / nível contém" hint="Ex.: CLASSE B"><Input className="h-9 w-44" value={f.classe} onChange={(e) => set({ ...f, classe: e.target.value })} /></FormField>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ simulação de impacto
type Grupo = { grupo: string; plano: string; pessoas: number; atual: string; simulado: string; aumento: string; patronal: string; contribuicao: string; custo_mensal: string; custo_anual: string; percentual_folha: string };
type Sim = {
  cenarios: { percentual: string; grupos: Grupo[]; total: Omit<Grupo, "grupo" | "plano" | "percentual_folha">; por_cargo: { grupo: string; cargo: string; pessoas: number; atual: string; aumento: string }[] }[];
  pessoas: number; teto_rgps: string; aliquota_segurado: string; aliquota_patronal: string; meses: number; avisos: string[];
};

export function ImpactSimulationPage() {
  return <RequirePermission module="folha.simulacao"><ImpactSimulation /></RequirePermission>;
}

function ImpactSimulation() {
  const [f, setF] = useState<Filtros>({ publico: ["APOSENTADORIA", "PENSAO"], planos: [], paridade: "", cargo: "", classe: "" });
  const [pcts, setPcts] = useState("3; 5; 8");
  const [anual13, setAnual13] = useState(true);
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<Sim | null>(null);
  const run = async () => {
    setBusy(true);
    try { setRes(await api<Sim>("folha/simulacao", { method: "POST", body: { ...f, percentuais: pcts.split(/[;\s]+/).filter(Boolean), anual_13: anual13 } })); }
    catch (e) { toast.error((e as Error).message); } finally { setBusy(false); }
  };
  const pct = (a: string, b: string) => (Number(b) ? `${((100 * Number(a)) / Number(b)).toFixed(2)}%` : "—");
  return (
    <>
      <PageHeader title="Simulação de impacto" description="Quanto custa um aumento? Escolha o público (ex.: aposentados professores) e um ou mais percentuais. Nada é gravado."
        breadcrumb={[{ label: "Simulação de Impacto" }]} actions={res ? <Button variant="outline" onClick={() => window.print()}><Printer /> Imprimir</Button> : undefined} />
      <Card className="print:hidden">
        <CardContent className="space-y-3 p-4">
          <PublicoFilters f={f} set={setF} />
          <div className="flex flex-wrap items-end gap-3">
            <FormField label="Percentuais (cenários)" hint="Separe por ponto e vírgula: 3; 5; 8"><Input className="h-9 w-56" value={pcts} onChange={(e) => setPcts(e.target.value)} /></FormField>
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={anual13} onChange={(e) => setAnual13(e.target.checked)} /> Impacto anual com 13º (×13)</label>
            <Button onClick={run} disabled={busy || !f.publico.length}>{busy ? <Loader2 className="animate-spin" /> : <Calculator />} Simular</Button>
          </div>
        </CardContent>
      </Card>
      {res && (
        <div className="mt-4 space-y-4">
          <p className="text-xs text-muted-foreground">{res.pessoas} pessoa(s) no público. Aposentados e pensionistas: valor do benefício × (1 + %); quem passa do teto do RGPS (R$ {brl(res.teto_rgps)}) contribui {(Number(res.aliquota_segurado) * 100).toLocaleString("pt-BR", { maximumFractionDigits: 2 })}% sobre o excedente, o que reduz o custo líquido.
            Ativos: só a parte reajustável do último contracheque (vencimento e adicionais em % do vencimento), mais a patronal de {(Number(res.aliquota_patronal) * 100).toLocaleString("pt-BR", { maximumFractionDigits: 2 })}%. {res.avisos.join(" ")}</p>
          {res.cenarios.map((c) => (
            <Card key={c.percentual}>
              <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2 space-y-0">
                <CardTitle>Cenário: aumento de {c.percentual.replace(".", ",")}%</CardTitle>
                <div className="flex flex-wrap gap-2 text-xs"><Badge variant="neutral">mensal: R$ {brl(c.total.custo_mensal)}</Badge><Badge variant="warning">anual ({res.meses} folhas): R$ {brl(c.total.custo_anual)}</Badge></div>
              </CardHeader>
              <CardContent className="space-y-3 text-xs">
                <Table>
                  <TableHeader><TableRow><TableHead>Grupo</TableHead><TableHead>Plano</TableHead><TableHead className="text-right">Pessoas</TableHead><TableHead className="text-right">Folha atual</TableHead><TableHead className="text-right">Aumento</TableHead><TableHead className="text-right">Patronal</TableHead><TableHead className="text-right">(−) Contribuição</TableHead><TableHead className="text-right">Custo mensal</TableHead><TableHead className="text-right">Custo anual</TableHead></TableRow></TableHeader>
                  <TableBody>
                    {c.grupos.map((g) => (
                      <TableRow key={g.grupo + g.plano}><TableCell>{g.grupo}</TableCell><TableCell>{g.plano}</TableCell><TableCell className="text-right">{g.pessoas}</TableCell><TableCell className="text-right">{brl(g.atual)}</TableCell>
                        <TableCell className="text-right">{brl(g.aumento)}</TableCell><TableCell className="text-right">{brl(g.patronal)}</TableCell><TableCell className="text-right">{brl(g.contribuicao)}</TableCell><TableCell className="text-right font-semibold">{brl(g.custo_mensal)}</TableCell><TableCell className="text-right font-semibold">{brl(g.custo_anual)}</TableCell></TableRow>))}
                    <TableRow className="font-bold"><TableCell colSpan={2}>Total</TableCell><TableCell className="text-right">{c.total.pessoas}</TableCell><TableCell className="text-right">{brl(c.total.atual)}</TableCell><TableCell className="text-right">{brl(c.total.aumento)}</TableCell><TableCell className="text-right">{brl(c.total.patronal)}</TableCell><TableCell className="text-right">{brl(c.total.contribuicao)}</TableCell><TableCell className="text-right">{brl(c.total.custo_mensal)}</TableCell><TableCell className="text-right">{brl(c.total.custo_anual)}</TableCell></TableRow>
                  </TableBody>
                </Table>
                {c.por_cargo.length > 0 && (
                  <details><summary className="cursor-pointer font-semibold">Por cargo (maiores impactos)</summary>
                    <Table><TableHeader><TableRow><TableHead>Grupo</TableHead><TableHead>Cargo</TableHead><TableHead className="text-right">Pessoas</TableHead><TableHead className="text-right">Folha atual</TableHead><TableHead className="text-right">Aumento mensal</TableHead><TableHead className="text-right">% do aumento total</TableHead></TableRow></TableHeader>
                      <TableBody>{c.por_cargo.map((p) => <TableRow key={p.grupo + p.cargo}><TableCell>{p.grupo}</TableCell><TableCell>{p.cargo}</TableCell><TableCell className="text-right">{p.pessoas}</TableCell><TableCell className="text-right">{brl(p.atual)}</TableCell><TableCell className="text-right">{brl(p.aumento)}</TableCell><TableCell className="text-right">{pct(p.aumento, c.total.aumento)}</TableCell></TableRow>)}</TableBody></Table>
                  </details>)}
              </CardContent>
            </Card>))}
        </div>)}
    </>
  );
}

// ------------------------------------------------------------------ reajuste em massa
type Reaj = { id: string; titulo: string; ato: string; processo_codigo?: string; vigencia: string; alvo: string; alvo_display: string; percentual: string; situacao: string; situacao_display: string; totais: Record<string, string | number>; filtros: Record<string, unknown>; estender_paridade: boolean; itens?: { grupo: string; descricao: string; anterior: string; novo: string }[] };

export function ReadjustmentPage() {
  return <RequirePermission module="folha.reajuste"><Readjustment /></RequirePermission>;
}

function Readjustment() {
  const { can } = useSession();
  const list = useSWR<Reaj[]>("folha/reajustes", fetcher);
  const [alvo, setAlvo] = useState("BENEFICIOS");
  const [form, setForm] = useState({ titulo: "", ato: "", vigencia: "", percentual: "" });
  const [processo, setProcesso] = useState<string | null>(null);
  const [f, setF] = useState<Filtros>({ publico: ["APOSENTADORIA", "PENSAO"], planos: [], paridade: "sem", cargo: "", classe: "" });
  const [estender, setEstender] = useState(false);
  const [cur, setCur] = useState<Reaj | null>(null);
  const [pwd, setPwd] = useState("");
  const [busy, setBusy] = useState(false);
  const criar = async () => {
    setBusy(true);
    try {
      const r = await api<Reaj>("folha/reajustes", { method: "POST", body: { alvo, ...form, ...f, estender_paridade: estender, processo } });
      setCur(r); list.mutate(); toast.success(`Reajuste simulado: ${r.totais.itens} item(ns). Confira a lista e aplique.`);
    } catch (e) { toast.error((e as Error).message); } finally { setBusy(false); }
  };
  const abrir = async (id: string) => { try { setCur(await api<Reaj>(`folha/reajustes/${id}`)); } catch (e) { toast.error((e as Error).message); } };
  const aplicar = async () => {
    if (!cur) return;
    setBusy(true);
    try { setCur(await api<Reaj>(`folha/reajustes/${cur.id}/aplicar`, { method: "POST", body: { password: pwd } })); setPwd(""); list.mutate(); toast.success("Reajuste aplicado."); }
    catch (e) { toast.error((e as Error).message); } finally { setBusy(false); }
  };
  const cancelar = async () => {
    if (!cur || !window.confirm("Cancelar este reajuste simulado?")) return;
    try { await api(`folha/reajustes/${cur.id}/cancelar`, { method: "POST", body: {} }); setCur(null); list.mutate(); } catch (e) { toast.error((e as Error).message); }
  };
  const set = (k: keyof typeof form, v: string) => setForm((x) => ({ ...x, [k]: v }));
  return (
    <>
      <PageHeader title="Reajuste em massa" description="Aplica um percentual (lei/decreto) a um público: aposentados e pensionistas sem paridade (índice do RGPS) ou a tabela de vencimentos dos ativos (os adicionais em % do vencimento acompanham), com extensão aos aposentados e pensionistas com paridade do mesmo cargo."
        breadcrumb={[{ label: "Folha de Pagamento" }, { label: "Reajuste em massa" }]} />
      <div className="grid gap-4 xl:grid-cols-12">
        <div className="space-y-4 xl:col-span-7">
          {can("folha.reajuste", "incluir") && (
            <Card>
              <CardHeader><CardTitle>Novo reajuste</CardTitle></CardHeader>
              <CardContent className="space-y-3 text-sm">
                <div className="flex rounded-md border p-0.5 text-xs">
                  {([["BENEFICIOS", "Aposentados e pensionistas (valor do benefício)"], ["ATIVOS", "Ativos (tabela de vencimentos — com reflexos)"]] as const).map(([k, l]) => (
                    <button key={k} type="button" onClick={() => setAlvo(k)} className={cn("flex-1 rounded px-3 py-1.5", alvo === k ? "bg-primary text-primary-foreground" : "text-muted-foreground")}>{l}</button>))}
                </div>
                <div className="grid gap-2 sm:grid-cols-2">
                  <FormField label="Descrição"><Input value={form.titulo} placeholder="Reajuste anual 2026" onChange={(e) => set("titulo", e.target.value)} /></FormField>
                  <FormField label="Lei / decreto"><Input value={form.ato} placeholder="Lei Municipal nº ..." onChange={(e) => set("ato", e.target.value)} /></FormField>
                  <FormField label="Vigência (a partir da competência)"><Input type="month" value={form.vigencia} onChange={(e) => set("vigencia", e.target.value)} /></FormField>
                  <FormField label="Percentual (%)"><Input inputMode="decimal" value={form.percentual} placeholder="5,5" onChange={(e) => set("percentual", e.target.value)} /></FormField>
                  <FormField label="Processo do Protocolo (lei/decreto anexado)" className="sm:col-span-2"><ProcessPicker value={processo} onChange={setProcesso} /></FormField>
                </div>
                {alvo === "BENEFICIOS" ? <PublicoFilters f={f} set={setF} onlyBenefits /> : (
                  <div className="space-y-2">
                    <div className="flex flex-wrap items-end gap-3">
                      <FormField label="Cargo contém" hint="vazio = todos os cargos da tabela"><Input className="h-9 w-56" value={f.cargo} onChange={(e) => setF({ ...f, cargo: e.target.value })} /></FormField>
                      <FormField label="Classe / nível contém"><Input className="h-9 w-44" value={f.classe} onChange={(e) => setF({ ...f, classe: e.target.value })} /></FormField>
                    </div>
                    <label className="flex items-center gap-2"><input type="checkbox" checked={estender} onChange={(e) => setEstender(e.target.checked)} /> Estender aos aposentados e pensionistas COM PARIDADE do mesmo cargo</label>
                  </div>)}
                <Button onClick={criar} disabled={busy}>{busy ? <Loader2 className="animate-spin" /> : <Calculator />} Simular a lista (ainda não aplica)</Button>
              </CardContent>
            </Card>)}
          {cur && (
            <Card>
              <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2 space-y-0">
                <CardTitle>{cur.titulo} — {cur.percentual.replace(".", ",")}% a partir de {cur.vigencia.slice(5, 7)}/{cur.vigencia.slice(0, 4)}</CardTitle>
                <Badge variant={cur.situacao === "APLICADO" ? "success" : cur.situacao === "CANCELADO" ? "neutral" : "warning"}>{cur.situacao_display}</Badge>
              </CardHeader>
              <CardContent className="space-y-3 text-xs">
                <p>{cur.ato}{cur.processo_codigo ? ` · processo ${cur.processo_codigo}` : ""} · {cur.alvo_display} · {cur.totais.itens} item(ns): de R$ {brl(cur.totais.anterior)} para R$ {brl(cur.totais.novo)} por mês.</p>
                <div className="max-h-96 overflow-auto">
                  <Table><TableHeader><TableRow><TableHead>Grupo</TableHead><TableHead>Quem / o quê</TableHead><TableHead className="text-right">Anterior</TableHead><TableHead className="text-right">Novo</TableHead></TableRow></TableHeader>
                    <TableBody>{(cur.itens ?? []).map((i, n) => <TableRow key={n}><TableCell>{i.grupo}</TableCell><TableCell>{i.descricao}</TableCell><TableCell className="text-right">{brl(i.anterior)}</TableCell><TableCell className="text-right">{brl(i.novo)}</TableCell></TableRow>)}</TableBody></Table>
                </div>
                {cur.situacao === "SIMULADO" && (
                  <div className="flex flex-wrap items-end gap-2 border-t pt-3">
                    {can("folha.reajuste", "aprovar") && <>
                      <FormField label="Sua senha (assinatura eletrônica)"><Input type="password" className="h-9 w-56" value={pwd} onChange={(e) => setPwd(e.target.value)} autoComplete="current-password" /></FormField>
                      <Button onClick={aplicar} disabled={busy || !pwd}>{busy ? <Loader2 className="animate-spin" /> : <Check />} Aplicar o reajuste</Button></>}
                    {can("folha.reajuste", "excluir") && <Button variant="ghost" onClick={cancelar}><Trash2 /> Cancelar</Button>}
                    <p className="w-full text-muted-foreground">Benefícios: cada um recebe o evento “Reajuste” e o novo valor a partir da vigência (a folha já fechada dessa competência impede — lance as diferenças). Ativos: nova vigência na tabela de vencimentos.</p>
                  </div>)}
              </CardContent>
            </Card>)}
        </div>
        <Card className="xl:col-span-5">
          <CardHeader><CardTitle>Reajustes</CardTitle></CardHeader>
          <div className="divide-y">
            {(list.data ?? []).map((r) => (
              <button key={r.id} type="button" onClick={() => abrir(r.id)} className={cn("block w-full px-4 py-2 text-left text-xs hover:bg-muted/50", cur?.id === r.id && "bg-primary-soft")}>
                <div className="flex items-center justify-between gap-2"><b>{r.titulo}</b><Badge variant={r.situacao === "APLICADO" ? "success" : r.situacao === "CANCELADO" ? "neutral" : "warning"}>{r.situacao_display}</Badge></div>
                <div className="text-muted-foreground">{r.percentual.replace(".", ",")}% · {r.vigencia.slice(5, 7)}/{r.vigencia.slice(0, 4)} · {r.alvo_display} · {r.totais.itens} item(ns)</div>
              </button>))}
            {list.data?.length === 0 && <p className="px-4 py-6 text-center text-xs text-muted-foreground"><FileText className="mx-auto mb-1 h-4 w-4" />Nenhum reajuste ainda.</p>}
          </div>
        </Card>
      </div>
    </>
  );
}
