"use client";

/**
 * REMESSA DA DELIBERAÇÃO 260 POR DIGITAÇÃO (sem PDF) — formulário passo a passo, na ordem do FATIMA. Grava nos mesmos
 * itens do checklist da remessa pela leitura (`leitura/busca.py`, endpoint `digitar/`), passa pelas mesmas conferências e
 * gera os mesmos arquivos. Ao lado de cada campo, a ajuda: o que é, por que o FATIMA pede e onde achar.
 * Backend: `leitura/digitacao.py` (criação, planilha de salários e relatório do que falta).
 */
import { useEffect, useMemo, useState } from "react";
import { maskByType, maskDate } from "@/lib/mask";
import { useRouter } from "next/navigation";
import useSWR from "swr";
import { toast } from "sonner";
import { AlertTriangle, ArrowLeft, ArrowRight, CheckCircle2, Circle, FileText, HelpCircle, Keyboard, Loader2, Plus, RefreshCw, Save, X } from "lucide-react";

import { CloseDialog, ExportCard, HelpLines, MissingReportButton, PlanilhaCard, SalaryGrid, br,
  type Checklist, type Item, type Origem } from "@/components/leitura/remessa";
import { FormField } from "@/components/shared/form-field";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/input";
import { api, fetcher } from "@/lib/api";
import { cn } from "@/lib/utils";

type Situacao = "CONSTA" | "FALTA" | "CONFERIR" | "SE_HOUVER" | "ANEXAR" | "NAO_LOCALIZADO" | "PRONTO" | "NAO_SE_APLICA";
export type Pendencias = {
  remessa: string; forma: string; servidor: string; matricula: string; processo: string;
  resumo: { obrigatorios: number; preenchidos: number; pct: number; faltam: number; conferir: number; pronto: boolean };
  configuracao: { titulo: string; falta: string[] }[];
  arquivos: { arquivo: string; rotulo: string; situacao: Situacao; falta: string[]; texto: string }[];
  passos: { numero: number; titulo: string; itens: { chave: string; rotulo: string; obrigatorio: boolean; valor: string; origem: string; nota: string; situacao: Situacao }[] }[];
};

const STEP_HELP: Record<number, string> = {
  1: "Quem é o servidor, o vínculo e o ato de aposentadoria. São as “Informações iniciais” do FATIMA (digitadas lá também — o sistema gera um resumo para copiar).",
  2: "Tempo de outros regimes averbado (certidões de tempo de contribuição — CTC). Se não houver, deixe em branco e siga.",
  3: "O último contracheque na atividade (antes da aposentadoria): o mês e cada rubrica com o valor.",
  4: "A base de contribuição de TODOS os meses, do ingresso (ou 07/1994) até a aposentadoria. Use a planilha modelo — ela já vem com os meses listados.",
  5: "O valor dos proventos e as parcelas como estão na portaria (média = uma “Parcela Única (MÉDIA)”; integralidade = parcela por parcela).",
  6: "Se o servidor acumula outro cargo, emprego ou aposentadoria.",
  7: "Documentos que o FATIMA pede anexados (PDF) no passo 7 dele. Nesta forma de trabalho o sistema não guarda os PDFs: separe-os para anexar lá.",
  8: "Confira o que falta, gere os arquivos para o “Importar Arquivos” do FATIMA e, se quiser, imprima o relatório do que falta para pedir ao órgão.",
};
const SIT: Record<Situacao, { label: string; cls: string }> = {
  CONSTA: { label: "Consta", cls: "text-success" }, PRONTO: { label: "Pronto", cls: "text-success" },
  FALTA: { label: "Falta", cls: "text-critical font-semibold" }, CONFERIR: { label: "Conferir", cls: "text-warning font-semibold" },
  SE_HOUVER: { label: "Só se houver", cls: "text-muted-foreground" }, ANEXAR: { label: "Anexar no FATIMA", cls: "text-muted-foreground" },
  NAO_LOCALIZADO: { label: "Não localizado", cls: "text-muted-foreground" }, NAO_SE_APLICA: { label: "Não se aplica", cls: "text-muted-foreground" },
};
const EXAMPLE: Record<string, string> = { "vinculo.matricula": "ex.: 12345 (igual à do FATIMA)", "processo.numero": "ex.: 158/2025",
  "ato.numero": "ex.: Portaria 123/2025", "servidor.sexo": "Feminino ou Masculino", "ato.meio_publicacao": "ex.: Diário Oficial do Município" };
const PLACEHOLDER: Record<string, string> = { data: "dd/mm/aaaa", competencia: "mm/aaaa", dinheiro: "1.234,56", cpf: "000.000.000-00",
  numero: "ex.: 123/2025", texto: "" };

/** Valor gravado → como aparece no campo (o que a pessoa digitaria). */
function toInput(tipo: string, v?: string): string {
  if (!v) return "";
  if (tipo === "dinheiro") return Number(v).toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  if (tipo === "cpf") return v.replace(/(\d{3})(\d{3})(\d{3})(\d{2})/, "$1.$2.$3-$4");
  if (tipo === "data" || tipo === "competencia") return br(v);
  return v;
}

const money = (v: string) => (v.includes(",") ? v.trim() : `${v.trim()},00`);

export function DigitacaoRemessa({ jobId }: { jobId: string }) {
  const router = useRouter();
  const base = `leitura/leituras/${jobId}`;
  const { data, mutate } = useSWR<Checklist>(`${base}/checklist`, fetcher);
  const [step, setStep] = useState(1);
  const [focus, setFocus] = useState<string>("");
  const [closing, setClosing] = useState<"concluir" | "reabrir" | null>(null);
  const pend = useSWR<Pendencias>(step === 8 ? `${base}/pendencias` : null, fetcher);
  const items = useMemo(() => data?.passos.flatMap((p) => p.itens) ?? [], [data]);
  useEffect(() => { window.scrollTo({ top: 0, behavior: "smooth" }); }, [step]);
  if (!data) return <Loader2 className="animate-spin" />;
  const readOnly = !!data.concluida;
  const changed = () => { mutate(); pend.mutate(); };
  const pct = data.obrigatorios ? Math.round((data.preenchidos / data.obrigatorios) * 100) : 0;
  const passo = data.passos.find((p) => p.numero === step);
  const fields = (passo?.itens ?? []).filter((i) => i.tipo !== "documento" && i.tipo !== "salarios");
  const focused = items.find((i) => i.chave === focus) ?? fields[0];
  const steps = [...data.passos.map((p) => ({ n: p.numero, t: p.titulo, ok: p.completo, f: `${p.feitos}/${p.total}` })),
    { n: 8, t: "Conferir e gerar", ok: false, f: "" }];
  const fund = items.find((i) => i.chave === "ato.fundamentacao_fatima");
  return (
    <div className="space-y-3">
      <Card className="space-y-3 p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Keyboard className="h-5 w-5 text-primary" />
            <div>
              <div className="text-sm font-semibold">Digitação passo a passo — {pct === 100 ? "todos os dados obrigatórios preenchidos" : `${data.preenchidos} de ${data.obrigatorios} dados obrigatórios`}</div>
              <div className="text-xs text-muted-foreground">Os campos seguem a ordem do FATIMA. Tudo é gravado na hora; pode parar e voltar depois.</div>
            </div>
          </div>
          <div className="flex min-w-[200px] flex-1 items-center gap-3 sm:max-w-xs">
            <div className="h-2 flex-1 overflow-hidden rounded-full bg-muted"><div className={cn("h-full rounded-full transition-all", pct === 100 ? "bg-success" : "bg-primary")} style={{ width: `${pct}%` }} /></div>
            <span className="text-xs font-medium tabular-nums">{pct}%</span>
          </div>
          <div className="flex flex-wrap gap-2">
            <MissingReportButton base={base} />
            {data.concluida
              ? <Button size="sm" variant="outline" onClick={() => setClosing("reabrir")}><RefreshCw /> Reabrir a remessa</Button>
              : <Button size="sm" onClick={() => setClosing("concluir")}><CheckCircle2 /> Concluir remessa</Button>}
          </div>
        </div>
        <ol className="flex flex-wrap gap-1.5" aria-label="Passos">
          {steps.map((s) => (
            <li key={s.n}>
              <button type="button" onClick={() => { setStep(s.n); setFocus(""); }} aria-current={step === s.n ? "step" : undefined}
                className={cn("flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs transition-colors hover:bg-muted",
                  step === s.n ? "border-primary bg-primary text-primary-foreground hover:bg-primary" : s.ok ? "border-success-border bg-success-soft text-success" : "")}>
                {s.ok && step !== s.n ? <CheckCircle2 className="h-3.5 w-3.5" /> : <span className={cn("flex h-4 w-4 items-center justify-center rounded-full text-[10px] font-semibold", step === s.n ? "bg-white/25" : "bg-muted")}>{s.n}</span>}
                {s.t}{s.f && <span className={cn("tabular-nums", step === s.n ? "text-primary-foreground/80" : "text-muted-foreground")}>{s.f}</span>}
              </button>
            </li>))}
        </ol>
      </Card>
      {data.concluida && (
        <div className="flex flex-wrap items-center gap-2 rounded-md border border-success-border bg-success-soft p-3 text-sm text-success">
          <CheckCircle2 className="h-5 w-5" /> Remessa concluída em {new Date(data.concluida.em).toLocaleString("pt-BR")}{data.concluida.por ? ` por ${data.concluida.por}` : ""}.
          <span className="text-xs text-muted-foreground">Os dados ficam só para consulta. Para alterar, reabra.</span>
        </div>)}
      {closing && <CloseDialog base={base} mode={closing} faltam={data.obrigatorios - data.preenchidos} onClose={() => setClosing(null)}
        onDone={(m) => { setClosing(null); changed(); if (m === "concluir") router.push("/deliberacao260"); }} />}

      <div className="rounded-md border border-primary/20 bg-primary-soft/40 px-3 py-2 text-sm">
        <b className="text-primary">Passo {step} — {steps.find((s) => s.n === step)?.t}.</b> <span className="text-muted-foreground">{STEP_HELP[step]}</span>
      </div>

      {step <= 6 && (
        <div className="grid gap-3 xl:grid-cols-[minmax(0,1fr)_340px]">
          <div className="min-w-0 space-y-3">
            {fields.length > 0 && (
              <Card className="divide-y">
                {fields.map((i) => <FieldRow key={i.chave} item={i} base={base} active={focused?.chave === i.chave} readOnly={readOnly}
                  onFocus={() => setFocus(i.chave)} onChanged={changed} />)}
              </Card>)}
            {step === 4 && <SalaryGrid grade={data.salarios} base={base} onView={() => undefined} onChanged={changed} typing readOnly={readOnly} />}
            {step === 5 && fund && (
              <PlanilhaCard base={base} fundamentacoes={fund.opcoes ?? []} escolhida={(fund.dado as { valor?: string } | null)?.valor ?? ""} onApplied={changed} />)}
          </div>
          <HelpPanel item={step === 4 && !focus ? items.find((i) => i.chave === "salarios") : focused} />
        </div>)}

      {step === 7 && <DocsStep items={passo?.itens ?? []} />}
      {step === 8 && (
        <div className="space-y-3">
          {pend.data ? <PendenciasView p={pend.data} onGo={(n, chave) => { setStep(n); setFocus(chave); }} /> : <Loader2 className="animate-spin" />}
          <ExportCard base={base} pronto={data.preenchidos === data.obrigatorios} />
        </div>)}

      <div className="flex justify-between">
        <Button variant="outline" disabled={step === 1} onClick={() => { setStep(step - 1); setFocus(""); }}><ArrowLeft /> Passo anterior</Button>
        {step < 8 && <Button onClick={() => { setStep(step + 1); setFocus(""); }}>Próximo passo <ArrowRight /></Button>}
      </div>
    </div>
  );
}

/** Explicação do campo escolhido: o que é, por que o FATIMA pede e onde achar. */
function HelpPanel({ item }: { item?: Item }) {
  return (
    <Card className="h-fit space-y-2 p-3 text-xs leading-relaxed text-muted-foreground xl:sticky xl:top-28">
      <div className="flex items-center gap-1.5 font-semibold text-primary"><HelpCircle className="h-4 w-4" /> {item ? item.rotulo : "Ajuda"}</div>
      {item?.ajuda ? <HelpLines ajuda={item.ajuda} /> : <p>Clique num campo para ver o que é, por que o FATIMA pede e onde achar o dado no processo.</p>}
      {item && <p className="border-t pt-2">{item.obrigatorio ? "Obrigatório para gerar os arquivos." : "Preencha só se o caso tiver essa situação."}</p>}
    </Card>
  );
}

/** Um campo do checklist: digitar, gravar (conferido pelo tipo no servidor), limpar. */
function FieldRow({ item, base, active, readOnly, onFocus, onChanged }: { item: Item; base: string; active: boolean; readOnly: boolean; onFocus: () => void; onChanged: () => void }) {
  const one = !Array.isArray(item.dado) ? item.dado : null;
  const saved = toInput(item.tipo, one?.valor);
  const [v, setV] = useState(saved || item.sugestao || "");
  const [busy, setBusy] = useState(false);
  useEffect(() => setV(saved || (item.tipo === "data" ? toInput("data", item.sugestao ?? "") : item.sugestao) || ""), [saved, item.sugestao, item.tipo]);
  const dirty = v.trim() !== saved;
  const save = async (value = v) => {
    if (!value.trim()) return;
    setBusy(true);
    try {
      await api(`${base}/digitar`, { method: "POST", body: { item: item.chave, valor: value } });
      toast.success(`${item.rotulo}: gravado.`);
      onChanged();
    } catch (e) { toast.error((e as Error).message); } finally { setBusy(false); }
  };
  const clear = (indice?: number) => api(`${base}/limpar-dado`, { method: "POST", body: { item: item.chave, indice } }).then(onChanged).catch((e) => toast.error((e as Error).message));
  const id = `campo-${item.chave}`;
  return (
    <div className={cn("grid gap-2 p-3 text-sm md:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]", active && "bg-primary-soft/30")} onFocusCapture={onFocus} onClick={onFocus}>
      <label htmlFor={id} className="flex items-start gap-2">
        {item.preenchido ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-success" /> : <Circle className={cn("mt-0.5 h-4 w-4 shrink-0", item.obrigatorio ? "text-warning" : "text-muted-foreground")} />}
        <span>
          <span className="font-medium">{item.rotulo}</span>
          <span className="block text-2xs text-muted-foreground">{item.obrigatorio ? "obrigatório" : "só se houver"}</span>
        </span>
      </label>
      <div className="min-w-0 space-y-1.5">
        {item.aviso && <p className="flex gap-1.5 rounded border border-warning/40 bg-warning-soft/40 p-1.5 text-xs"><AlertTriangle className="h-3.5 w-3.5 shrink-0 text-warning" />{item.aviso}</p>}
        {item.tipo === "linhas" ? <LinesField item={item} id={id} readOnly={readOnly} busy={busy} onAdd={save} onRemove={clear} /> : (
          <div className="flex items-center gap-2">
            {item.tipo === "opcao" ? (
              <Select id={id} value={v} disabled={readOnly} onChange={(e) => setV(e.target.value)} className="h-9 min-w-0 flex-1"><option value="">Selecione</option>
                {(item.opcoes ?? []).map((o) => <option key={o} value={o}>{o}</option>)}</Select>
            ) : item.tipo === "sim_nao" ? (
              <Select id={id} value={v} disabled={readOnly} onChange={(e) => setV(e.target.value)} className="h-9 w-48"><option value="">Selecione</option>
                <option value="SIM">{item.chave === "acumulacao" ? "Sim, acumula" : "Sim"}</option><option value="NAO">{item.chave === "acumulacao" ? "Não acumula" : "Não"}</option></Select>
            ) : (
              <Input id={id} value={v} disabled={readOnly} onChange={(e) => setV(maskByType(item.tipo, e.target.value))} onKeyDown={(e) => e.key === "Enter" && dirty && save()}
                placeholder={EXAMPLE[item.chave] ?? PLACEHOLDER[item.tipo] ?? ""} inputMode={["data", "competencia", "dinheiro", "cpf"].includes(item.tipo) ? "numeric" : undefined}
                className={cn("h-9 min-w-0 flex-1", item.tipo === "dinheiro" && "text-right tabular-nums")} />
            )}
            {!readOnly && dirty && <Button size="sm" disabled={busy || !v.trim()} onClick={() => save()}>{busy ? <Loader2 className="animate-spin" /> : <Save />} Gravar</Button>}
            {!readOnly && !dirty && item.preenchido && <Button size="icon" variant="ghost" className="h-8 w-8" aria-label={`Apagar ${item.rotulo}`} title="Apagar" onClick={() => clear()}><X /></Button>}
          </div>)}
        {!item.preenchido && item.sugestao && v === (item.tipo === "data" ? toInput("data", item.sugestao) : item.sugestao) && (
          <p className="text-2xs text-primary">Sugestão do sistema (configuração do RPPS ou outro campo) — confira e clique em Gravar.</p>)}
        {one?.por && <p className="text-2xs text-muted-foreground">gravado por {one.por}</p>}
      </div>
    </div>
  );
}

const ORIGENS: [string, string][] = [["INSS iniciativa privada", "INSS — empresa privada"], ["INSS órgão público", "INSS — órgão público (prefeitura, estado...)"],
  ["RPPS outro órgão", "Regime próprio de outro ente"], ["militar Forças Armadas", "Forças Armadas"]];

/** Itens com várias linhas: rubricas (descrição + valor) ou períodos de certidão (início, fim, origem, dias). */
function LinesField({ item, id, readOnly, busy, onAdd, onRemove }: { item: Item; id: string; readOnly: boolean; busy: boolean;
  onAdd: (v: string) => Promise<void>; onRemove: (i: number) => void }) {
  const rows = (Array.isArray(item.dado) ? item.dado : []) as (Origem & { valores: string[] })[];
  const tempo = item.chave === "tempo.certidoes";
  const acumula = item.chave === "acumulacao.vinculos";
  const [e, setE] = useState("");
  const [a, setA] = useState("");
  const [b, setB] = useState("");
  const [c, setC] = useState(tempo ? ORIGENS[0][0] : "");
  const [d, setD] = useState("");
  const ok = tempo ? a && b : acumula ? a.trim() && b.trim() && e.trim() : a.trim() && b.trim();
  const add = async () => {
    if (!ok) return;
    const clean = (x: string) => x.replace(/\|/g, " ").trim();
    await onAdd(tempo ? `${c} ${a} a ${b}${d ? ` ${d} dias` : ""}`
      : acumula ? [a, b, d, e].map(clean).join(" | ") : `${a.trim()} ${money(b)}`);
    setA(""); setB(""); setD(""); setE("");
  };
  return (
    <div className="space-y-1.5">
      {rows.length > 0 && (
        <ul className="divide-y rounded border text-xs">
          {rows.map((r, k) => (
            <li key={k} className="flex items-center justify-between gap-2 px-2 py-1">
              <span className="min-w-0 break-words">{r.trecho}</span>
              {!readOnly && <Button size="icon" variant="ghost" className="h-6 w-6" aria-label="Retirar linha" onClick={() => onRemove(k)}><X /></Button>}
            </li>))}
        </ul>)}
      {!readOnly && (
        <div className="flex flex-wrap items-end gap-2 rounded border border-dashed p-2">
          {acumula ? (
            <>
              <FormField label="Órgão ou entidade" htmlFor={id} className="min-w-0 flex-1"><Input id={id} className="h-8" value={a} onChange={(ev) => setA(ev.target.value)}
                placeholder="ex.: Secretaria Estadual de Saúde" /></FormField>
              <FormField label="Matrícula" htmlFor={`${id}-m`}><Input id={`${id}-m`} className="h-8 w-28" value={b} onChange={(ev) => setB(ev.target.value)} /></FormField>
              <FormField label="Município" htmlFor={`${id}-u`}><Input id={`${id}-u`} className="h-8 w-40" value={d} onChange={(ev) => setD(ev.target.value)} /></FormField>
              <FormField label="Cargo" htmlFor={`${id}-c`} className="min-w-0 flex-1"><Input id={`${id}-c`} className="h-8" value={e} onChange={(ev) => setE(ev.target.value)}
                onKeyDown={(ev) => ev.key === "Enter" && add()} placeholder="ex.: Professor" /></FormField>
            </>
          ) : tempo ? (
            <>
              <FormField label="Origem" htmlFor={`${id}-o`}><Select id={`${id}-o`} className="h-8" value={c} onChange={(e) => setC(e.target.value)}>
                {ORIGENS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></FormField>
              <FormField label="Início" htmlFor={id}><Input id={id} className="h-8 w-28" value={a} onChange={(e) => setA(maskDate(e.target.value))} placeholder="dd/mm/aaaa" inputMode="numeric" maxLength={10} /></FormField>
              <FormField label="Fim" htmlFor={`${id}-f`}><Input id={`${id}-f`} className="h-8 w-28" value={b} onChange={(e) => setB(maskDate(e.target.value))} placeholder="dd/mm/aaaa" inputMode="numeric" maxLength={10} /></FormField>
              <FormField label="Dias líquidos" htmlFor={`${id}-d`}><Input id={`${id}-d`} className="h-8 w-20" value={d} onChange={(e) => setD(e.target.value.replace(/\D/g, ""))} placeholder="da CTC" /></FormField>
            </>
          ) : (
            <>
              <FormField label="Rubrica (descrição)" htmlFor={id} className="min-w-0 flex-1"><Input id={id} className="h-8" value={a} onChange={(e) => setA(e.target.value)}
                placeholder={item.chave === "proventos.rubricas" ? "ex.: Parcela Única (MÉDIA)" : "ex.: Vencimento base"} /></FormField>
              <FormField label="Valor (R$)" htmlFor={`${id}-v`}><Input id={`${id}-v`} className="h-8 w-28 text-right" value={b} onChange={(e) => setB(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && add()} placeholder="1.234,56" /></FormField>
            </>
          )}
          <Button size="sm" variant="outline" disabled={busy || !ok} onClick={add}><Plus /> Incluir</Button>
        </div>)}
    </div>
  );
}

function DocsStep({ items }: { items: Item[] }) {
  return (
    <Card className="divide-y text-sm">
      {items.filter((i) => i.tipo === "documento").map((i) => (
        <div key={i.chave} className="grid gap-1 p-3 md:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
          <div className="flex items-start gap-2 font-medium"><FileText className="mt-0.5 h-4 w-4 shrink-0 text-primary" />{i.rotulo}</div>
          <div className="text-xs text-muted-foreground">{i.ajuda ? <>{i.ajuda.por_que} <b className="text-foreground">Onde achar:</b> {i.ajuda.onde}</> : "Anexar no passo 7 do FATIMA."}</div>
        </div>))}
    </Card>
  );
}

/** O que falta (e o que conferir) para gerar os arquivos — com atalho para o campo. */
export function PendenciasView({ p, onGo }: { p: Pendencias; onGo?: (passo: number, chave: string) => void }) {
  const s = p.resumo;
  const open = p.passos.flatMap((st) => st.itens.filter((i) => i.situacao === "FALTA" || i.situacao === "CONFERIR").map((i) => ({ ...i, passo: st.numero, titulo: st.titulo })));
  return (
    <div className="grid gap-3 lg:grid-cols-2">
      <Card className="space-y-3 p-4 text-sm">
        <div className={cn("rounded-md border p-3", s.pronto ? "border-success-border bg-success-soft text-success" : "border-warning-border bg-warning-soft")}>
          <b>{s.pronto ? "Tudo pronto para gerar os arquivos." : `Faltam ${s.faltam} dado(s) obrigatório(s)${s.conferir ? ` e ${s.conferir} a conferir` : ""}.`}</b>
          <div className="text-xs text-muted-foreground">Obrigatórios preenchidos: {s.preenchidos} de {s.obrigatorios} ({s.pct}%).</div>
        </div>
        {p.configuracao.length > 0 && (
          <div className="rounded border border-critical-border bg-critical-soft p-2 text-xs text-critical">
            <b>Configuração do RPPS incompleta:</b> {p.configuracao.map((c) => `${c.titulo} (${c.falta.join("; ") || "incompleta"})`).join(" · ")}
          </div>)}
        <div>
          <div className="mb-1 font-medium">Arquivos para o FATIMA</div>
          <ul className="space-y-1 text-xs">
            {p.arquivos.map((f) => (
              <li key={f.arquivo} className="flex items-start gap-2">
                {f.situacao === "PRONTO" ? <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-success" /> : f.situacao === "FALTA" ? <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-critical" /> : <Circle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-muted-foreground" />}
                <span><b>{f.arquivo}</b> <span className="text-muted-foreground">({f.rotulo})</span> — <span className={SIT[f.situacao].cls}>{SIT[f.situacao].label}</span>
                  {f.situacao !== "PRONTO" && <span className="block text-muted-foreground">{f.texto}</span>}</span>
              </li>))}
          </ul>
        </div>
      </Card>
      <Card className="space-y-2 p-4 text-sm">
        <div className="flex items-center justify-between"><span className="font-medium">O que falta ou precisa conferir</span>
          <Badge variant={open.length ? "warning" : "success"}>{open.length} item(ns)</Badge></div>
        {!open.length && <p className="text-xs text-muted-foreground">Nada pendente nos dados obrigatórios.</p>}
        <ul className="max-h-[420px] space-y-1.5 overflow-y-auto pr-1 text-xs thin-scroll">
          {open.map((i) => (
            <li key={i.chave} className="rounded border p-2">
              <div className="flex items-start justify-between gap-2">
                <span><span className={SIT[i.situacao].cls}>{SIT[i.situacao].label}</span> · <b>{i.rotulo}</b> <span className="text-muted-foreground">(passo {i.passo})</span></span>
                {onGo && <Button size="sm" variant="ghost" className="h-6 shrink-0" onClick={() => onGo(i.passo, i.chave)}>Ir ao campo <ArrowRight /></Button>}
              </div>
              {i.nota && <p className="mt-0.5 text-muted-foreground">{i.nota}</p>}
            </li>))}
        </ul>
      </Card>
    </div>
  );
}
