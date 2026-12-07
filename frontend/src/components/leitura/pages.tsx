"use client";

/**
 * Leitura inteligente de processos: envie os PDFs (mesmo digitalizados), a IA reconhece cada documento e extrai os
 * dados com a página de origem; a equipe confere ao lado do documento e aplica ao cadastro.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { maskDate } from "@/lib/mask";
import { useRouter, useSearchParams } from "next/navigation";
import useSWR from "swr";
import { toast } from "sonner";
import {
  AlertTriangle, Check, CheckCheck, CircleCheck, Eraser, Eye, EyeOff, FileSearch, FileUp, KeyRound, Loader2, PlugZap,
  RotateCcw, Sparkles, Trash2, Undo2, XCircle,
} from "lucide-react";

import { useSession } from "@/components/providers/session-provider";
import { EmptyRow, ErrorState } from "@/components/shared/data-states";
import { FormField } from "@/components/shared/form-field";
import { PageHeader } from "@/components/shared/page-header";
import { RequirePermission } from "@/components/shared/require-permission";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { api, fetcher, type Paginated } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { cn } from "@/lib/utils";

import { ImplantCard, OrganizeCard } from "./processo";

type Settings = {
  motor: "LOCAL" | "ANTHROPIC"; motores: { value: string; label: string }[]; pronto: boolean;
  ativo: boolean; chave_cadastrada: boolean; chave_final: string; modelo: string; modelos: { value: string; label: string }[];
  ciencia_privacidade: boolean; ultimo_teste: string | null; resultado_teste: string; pode_configurar: boolean;
};
type Progress = { total: number; lidos: number; erros: number; situacao: string; tokens_entrada: number; tokens_saida: number; custo_estimado_usd: number; motor: string; paginas: number; paginas_lidas: number };
type Job = { id: string; title: string; engine: string; status: string; status_display: string; person: string | null; person_name: string; created_at: string; created_by_name: string; applied_at: string | null; andamento: Progress; concession: string | null; archived?: boolean;
  finalidade: "TCE_FOLHA" | "TCE" | "FOLHA"; usa_folha: boolean };
type Field = { id: string; chave: string; rotulo: string; valor: string; original: string; pagina: number; trecho: string; confianca: "alta" | "media" | "baixa"; confirmado: boolean; ignorado: boolean; caixa?: number[] | null; motivo?: string; manual?: boolean };
type Row = { periodo: string; bruto: number | null; faltas: number | null; licencas: number | null; suspensoes: number | null; outras: number | null; liquido: number | null; pagina: number; corrigido?: boolean; suspeito?: boolean };
type Rub = { codigo: string; descricao: string; referencia: string; valor: string; natureza: string; pagina: number };
type Doc = { id: string; tipo: string; tipo_display: string; titulo: string; pagina_inicial: number; pagina_final: number; legibilidade: string; observacoes: string; campos: Field[]; frequencia: Row[]; rubricas: Rub[]; uso?: "atividade"; uso_motivo?: string; manual?: boolean };
type FileRow = { id: string; nome: string; situacao: "PENDENTE" | "LIDO" | "ERRO"; erro: string; documentos: Doc[]; paginas: number; paginas_lidas: number };
type Check = { nivel: "erro" | "aviso" | "ok"; titulo: string; detalhe: string; refs: { arquivo: string; arquivo_id: string; documento: string; pagina: number; campo: string | null }[] };
type Coverage = {
  itens: { grupo: string; campo: string; situacao: "confirmado" | "identificado" | "nao_localizado"; chave?: string; tipo?: string }[];
  total: number; confirmados: number; identificados: number; nao_localizados: number;
};
type JobDetail = Job & { arquivos: FileRow[]; conferencias: Check[]; aplicado: Record<string, string[]>; deliberacao260?: Coverage };

/** Datas na tela em dd/mm/aaaa (competência mm/aaaa); por dentro o sistema guarda aaaa-mm-dd / aaaa-mm. */
export function toBr(v: string): string {
  let m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(v ?? "");
  if (m) return `${m[3]}/${m[2]}/${m[1]}`;
  m = /^(\d{4})-(\d{2})$/.exec(v ?? "");
  return m ? `${m[2]}/${m[1]}` : v;
}
export function toIso(v: string): string {
  const t = (v ?? "").trim();
  let m = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/.exec(t);
  if (m) return `${m[3]}-${m[2].padStart(2, "0")}-${m[1].padStart(2, "0")}`;
  m = /^(\d{1,2})\/(\d{4})$/.exec(t);
  return m ? `${m[2]}-${m[1].padStart(2, "0")}` : t;
}

const CONF: Record<string, "success" | "warning" | "critical"> = { alta: "success", media: "warning", baixa: "critical" };
const usd = (v: number) => `US$ ${v.toFixed(2)}`;
type Viewer = { file: string; page: number; caixa?: number[] | null };

export function ReadingPage() {
  return <RequirePermission module="concessao.leitura"><Reading /></RequirePermission>;
}

function Reading() {
  const { can } = useSession();
  const router = useRouter();
  const sel = useSearchParams().get("l");
  const settings = useSWR<Settings>("leitura/configuracao", fetcher);
  const [antigas, setAntigas] = useState(false);
  const jobs = useSWR<Paginated<Job>>(`leitura/leituras?page_size=50${antigas ? "&arquivadas=1" : ""}`, fetcher);
  const [showConfig, setShowConfig] = useState(false);
  const [cleaning, setCleaning] = useState(false);
  const clear = async () => {
    const list = jobs.data?.results.filter((j) => !j.archived) ?? [];
    const abertas = list.filter((j) => j.status === "LENDO" || j.status === "CONFERENCIA").length;
    if (!list.length) { toast.info("A lista já está limpa."); return; }
    if (!window.confirm(`Limpar a lista de leituras?\n\n${list.length} leitura(s) sairão da lista` +
      (abertas ? `; ${abertas} ainda em conferência será(ão) DESCARTADA(S) — o que não foi aplicado não vai para o cadastro` : "") +
      ".\nNada é apagado: os PDFs ficam guardados e podem ser vistos em \"Mostrar antigas\".")) return;
    setCleaning(true);
    try {
      const r = await api<{ arquivadas: number; descartadas: number }>("leitura/leituras/limpar", { method: "POST" });
      toast.success(`Lista limpa: ${r.arquivadas} leitura(s) arquivada(s)${r.descartadas ? `, ${r.descartadas} descartada(s)` : ""}. Pode enviar os PDFs do próximo servidor.`);
      router.replace("?");
      setAntigas(false);
      jobs.mutate();
    } catch (err) {
      toast.error((err as Error).message);
    } finally {
      setCleaning(false);
    }
  };
  const open = (id: string) => router.replace(`?l=${id}`);
  const s = settings.data;
  return (
    <>
      <PageHeader title="Leitura inteligente de processos"
        description="Envie os PDFs do processo como chegaram (mesmo digitalizados). A inteligência artificial reconhece cada documento e lê os dados; a equipe só confere ao lado do documento e aplica ao cadastro."
        breadcrumb={[{ label: "Concessão de Benefícios" }, { label: "Leitura inteligente" }]}
        actions={s?.pode_configurar && <Button variant="outline" onClick={() => setShowConfig((v) => !v)}><KeyRound /> Configurar leitura</Button>} />
      {settings.error && <ErrorState error={settings.error} />}
      {s && showConfig && <SettingsCard s={s} onSaved={() => settings.mutate()} />}
      {s && !s.pronto && !s.pode_configurar && <Card className="mb-4"><CardContent className="p-4 text-sm">A leitura por inteligência artificial não está ativa. Peça a quem administra o sistema.</CardContent></Card>}
      {s && <div className="mb-3 text-xs text-muted-foreground">Motor de leitura: <b>{s.motor === "LOCAL" ? "leitura local gratuita (OCR no próprio servidor — nenhum documento sai do computador)" : "inteligência artificial (API da Anthropic)"}</b></div>}
      <div className="grid gap-4 xl:grid-cols-12">
        <div className="space-y-4 xl:col-span-3">
          {s?.pronto && can("concessao.leitura", "incluir") && <NewJob onCreated={(id) => { jobs.mutate(); open(id); }} />}
          <Card>
            <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2 space-y-0">
              <CardTitle>Leituras</CardTitle>
              <div className="flex items-center gap-1">
                <Button size="sm" variant="ghost" className="h-7 text-2xs" onClick={() => setAntigas((v) => !v)}>
                  {antigas ? "Ocultar antigas" : "Mostrar antigas"}
                </Button>
                {can("concessao.leitura", "editar") && (
                  <Button size="sm" variant="outline" className="h-7 text-xs" onClick={clear} disabled={cleaning || !jobs.data?.results.some((j) => !j.archived)}>
                    {cleaning ? <Loader2 className="animate-spin" /> : <Eraser />} Limpar leituras
                  </Button>
                )}
              </div>
            </CardHeader>
            <div className="divide-y">
              {jobs.data?.results.map((j) => (
                <button key={j.id} type="button" onClick={() => open(j.id)} className={cn("block w-full px-4 py-2.5 text-left hover:bg-muted/50", sel === j.id && "bg-primary-soft")}>
                  <div className="text-[13px] font-semibold text-primary-strong">{j.title}</div>
                  <div className="flex flex-wrap items-center gap-1.5 text-2xs text-muted-foreground">
                    <Badge variant={j.status === "APLICADO" ? "success" : j.status === "CONFERENCIA" ? "warning" : j.status === "LENDO" ? "info" : "neutral"}>{j.status_display}</Badge>
                    {j.andamento.lidos}/{j.andamento.total} arquivo(s) · {formatDateTime(j.created_at)}
                  </div>
                  {j.person_name && <div className="text-2xs">{j.person_name}</div>}
                  {j.archived && <div className="text-2xs text-muted-foreground">arquivada</div>}
                </button>
              ))}
              {jobs.data?.results.length === 0 && <div className="px-4 py-6 text-center text-xs text-muted-foreground">Nenhuma leitura na lista. Envie os PDFs do servidor acima.</div>}
            </div>
          </Card>
        </div>
        <div className="xl:col-span-9">
          {sel ? <JobView id={sel} onChanged={() => jobs.mutate()} /> : (
            <Card><CardContent className="space-y-2 p-6 text-sm text-muted-foreground">
              <p className="flex items-center gap-2 font-medium text-foreground"><Sparkles className="h-4 w-4 text-primary" /> Como funciona</p>
              <ol className="list-decimal space-y-1 pl-5">
                <li>Envie todos os PDFs do processo (ato, CTC, histórico funcional, contracheques, RG/CPF, requerimento…).</li>
                <li>O sistema reconhece cada documento e lê os dados — inclusive de folhas digitalizadas.</li>
                <li>Confira: cada dado aparece com a página de onde veio. Confirme, corrija ou ignore.</li>
                <li>O sistema confere os documentos entre si (CPF, nascimento, contas da CTC, totais do contracheque).</li>
                <li>Aplique: pessoa, vínculo, averbações, faltas e os arquivos vão para a Pasta do Servidor.</li>
              </ol>
            </CardContent></Card>
          )}
        </div>
      </div>
    </>
  );
}

// ------------------------------------------------------------------ configuração
function SettingsCard({ s, onSaved }: { s: Settings; onSaved: () => void }) {
  const [key, setKey] = useState("");
  const [show, setShow] = useState(false);
  const [model, setModel] = useState(s.modelo);
  const [engine, setEngine] = useState(s.motor);
  const [ack, setAck] = useState(s.ciencia_privacidade);
  const [busy, setBusy] = useState(false);
  const save = async (enabled?: boolean) => {
    setBusy(true);
    try {
      await api("leitura/configuracao", { method: "POST", body: { engine, api_key: key || undefined, model, privacy_ack: ack, ...(enabled !== undefined ? { enabled } : {}) } });
      toast.success(enabled === undefined ? "Configuração salva." : enabled ? "Leitura inteligente ativada." : "Leitura inteligente desativada.");
      setKey("");
      onSaved();
    } catch (err) { toast.error((err as Error).message); } finally { setBusy(false); }
  };
  const test = async () => {
    setBusy(true);
    try {
      const r = await api<{ resultado: string }>("leitura/configuracao/testar", { method: "POST", body: {} });
      if (r.resultado.startsWith("Falhou")) toast.error(r.resultado); else toast.success(r.resultado);
      onSaved();
    } catch (err) { toast.error((err as Error).message); } finally { setBusy(false); }
  };
  if (!s.pode_configurar) return null;
  return (
    <Card className="mb-4">
      <CardHeader><CardTitle className="flex items-center gap-2"><KeyRound className="h-4 w-4" /> Motor de leitura</CardTitle></CardHeader>
      <CardContent className="grid gap-3 text-xs md:grid-cols-2">
        <FormField label="Como ler os documentos" htmlFor="ai-engine" className="md:col-span-2"
          hint={engine === "LOCAL" ? "Gratuito e sem internet. Lê o texto das folhas digitalizadas; a equipe confere e corrige com a página ao lado." : "Mais precisa (entende tabelas e documentos difíceis), paga por uso com chave da Anthropic."}>
          <Select id="ai-engine" value={engine} onChange={(e) => setEngine(e.target.value as Settings["motor"])}>{s.motores.map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}</Select>
        </FormField>
        {engine === "LOCAL" ? (
          <div className="flex gap-2 md:col-span-2"><Button size="sm" onClick={() => save()} disabled={busy}>{busy && <Loader2 className="animate-spin" />} Salvar</Button></div>
        ) : <>
        <FormField label={s.chave_cadastrada ? `Chave de API (cadastrada, final ${s.chave_final}) — preencha só para trocar` : "Chave de API"} htmlFor="ai-key"
          hint="Gerada em console.anthropic.com › API Keys. Fica criptografada no servidor e nunca aparece de novo.">
          <div className="flex gap-1"><Input id="ai-key" type={show ? "text" : "password"} autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)} placeholder="sk-ant-…" />
            <Button type="button" size="icon" variant="ghost" onClick={() => setShow((v) => !v)} aria-label="Mostrar">{show ? <EyeOff /> : <Eye />}</Button></div>
        </FormField>
        <FormField label="Modelo" htmlFor="ai-model" hint="Opus: máxima precisão em documentos difíceis. Sonnet: cerca de metade do custo.">
          <Select id="ai-model" value={model} onChange={(e) => setModel(e.target.value)}>{s.modelos.map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}</Select>
        </FormField>
        <label className="flex items-start gap-2 md:col-span-2">
          <input type="checkbox" className="mt-0.5 h-4 w-4" checked={ack} onChange={(e) => setAck(e.target.checked)} />
          <span>Estou ciente de que os documentos (com dados pessoais) são enviados à Anthropic para leitura, nos termos do contrato da API, e de que o órgão deve informar esse tratamento aos segurados (LGPD). Os dados lidos só vão ao cadastro depois da conferência da equipe.</span>
        </label>
        {s.ultimo_teste && <div className="md:col-span-2 text-muted-foreground">Último teste ({formatDateTime(s.ultimo_teste)}): {s.resultado_teste}</div>}
        <div className="flex flex-wrap gap-2 md:col-span-2">
          {s.chave_cadastrada && s.ativo && <Button size="sm" onClick={() => save()} disabled={busy}>{busy && <Loader2 className="animate-spin" />} Salvar</Button>}
          {s.chave_cadastrada && <Button size="sm" variant="outline" onClick={test} disabled={busy}><PlugZap /> Testar chave</Button>}
          {!s.ativo && <Button size="sm" onClick={() => save(true)} disabled={busy || !ack || (!s.chave_cadastrada && !key)}>{busy && <Loader2 className="animate-spin" />} Salvar e ativar a IA</Button>}
        </div>
        </>}
      </CardContent>
    </Card>
  );
}

// ------------------------------------------------------------------ nova leitura
export function NewJob({ onCreated }: { onCreated: (id: string) => void }) {
  const [title, setTitle] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [busy, setBusy] = useState(false);
  const [drag, setDrag] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const add = (list: FileList | null) => setFiles((cur) => [...cur, ...Array.from(list ?? []).filter((f) => f.name.toLowerCase().endsWith(".pdf"))]);
  const send = async () => {
    setBusy(true);
    try {
      const fd = new FormData();
      fd.append("titulo", title || files[0]?.name.replace(/\.pdf$/i, "") || "Processo");
      files.forEach((f) => fd.append("arquivos", f));
      const res = await fetch("/api/backend/leitura/leituras", { method: "POST", body: fd, credentials: "same-origin" });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail || "Falha ao enviar os arquivos.");
      setFiles([]);
      setTitle("");
      onCreated(body.id);
    } catch (err) { toast.error((err as Error).message); } finally { setBusy(false); }
  };
  return (
    <Card>
      <CardHeader><CardTitle>Nova leitura</CardTitle></CardHeader>
      <CardContent className="space-y-2 text-xs">
        <Input placeholder="Descrição (ex.: Processo 158/2025 — aposentadoria)" value={title} onChange={(e) => setTitle(e.target.value)} />
        <div onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)}
          onDrop={(e) => { e.preventDefault(); setDrag(false); add(e.dataTransfer.files); }}
          onClick={() => input.current?.click()}
          className={cn("cursor-pointer rounded-md border-2 border-dashed p-4 text-center text-muted-foreground", drag && "border-primary bg-primary-soft")}>
          <FileUp className="mx-auto mb-1 h-5 w-5" />Arraste os PDFs aqui ou clique para escolher
          <input ref={input} type="file" accept=".pdf,application/pdf" multiple className="hidden" onChange={(e) => add(e.target.files)} />
        </div>
        {files.length > 0 && <ul className="max-h-40 space-y-0.5 overflow-auto">{files.map((f, i) => (
          <li key={i} className="flex justify-between gap-2"><span className="truncate">{f.name}</span>
            <button type="button" className="text-muted-foreground hover:text-critical" onClick={() => setFiles((c) => c.filter((_, j) => j !== i))} aria-label="Remover">×</button></li>))}</ul>}
        <Button className="w-full" onClick={send} disabled={busy || !files.length}>{busy ? <Loader2 className="animate-spin" /> : <FileSearch />} Ler {files.length || ""} arquivo(s)</Button>
      </CardContent>
    </Card>
  );
}

// ------------------------------------------------------------------ leitura: andamento, conferência e aplicação
/** Preparação para a Deliberação 260: o que a leitura já encontrou, conferiu ou não localizou. */
function CoverageCard({ c, job, editable, onChanged }: { c: Coverage; job: JobDetail; editable: boolean; onChanged: () => void }) {
  const [open, setOpen] = useState(false);
  const [mark, setMark] = useState<Coverage["itens"][number] | null>(null);
  const groups = Array.from(new Set(c.itens.map((i) => i.grupo)));
  const pct = Math.round((100 * (c.confirmados + c.identificados)) / Math.max(1, c.total));
  const tone = { confirmado: "border-success-border bg-success-soft text-success", identificado: "border-warning bg-warning-soft/60",
    nao_localizado: "border-dashed bg-muted/40 text-muted-foreground" } as const;
  const label = { confirmado: "conferido", identificado: "a conferir", nao_localizado: "não localizado" } as const;
  return (
    <Card>
      <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2 space-y-0">
        <CardTitle>Preparação para a Deliberação 260</CardTitle>
        <div className="flex flex-wrap items-center gap-1.5 text-xs">
          <Badge variant="success">{c.confirmados} conferido(s)</Badge>
          <Badge variant="warning">{c.identificados} a conferir</Badge>
          <Badge variant="neutral">{c.nao_localizados} não localizado(s)</Badge>
          <Button size="sm" variant="ghost" className="h-7" onClick={() => setOpen((v) => !v)}>{open ? "Resumir" : "Ver campos"}</Button>
        </div>
      </CardHeader>
      <CardContent className="space-y-2 text-xs">
        <div className="h-2 overflow-hidden rounded-full bg-muted"><div className="h-full bg-success" style={{ width: `${pct}%` }} /></div>
        <p className="text-muted-foreground">{pct}% dos dados exigidos já encontrados no processo. Os não localizados podem estar em documento que não
          veio no PDF, ou ser completados depois na concessão (quadro “Deliberação 260 — arquivos do SIGFIS”).</p>
        <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
          {groups.map((g) => {
            const its = c.itens.filter((i) => i.grupo === g);
            const miss = its.filter((i) => i.situacao === "nao_localizado").length;
            return (
              <div key={g} className="rounded-md border p-2">
                <div className="flex items-center justify-between font-semibold"><span>{g}</span>
                  <span className={miss ? "text-muted-foreground" : "text-success"}>{miss ? `${its.length - miss}/${its.length}` : "completo"}</span></div>
                {(open || miss > 0) && (
                  <div className="mt-1 flex flex-wrap gap-1">
                    {its.filter((i) => open || i.situacao === "nao_localizado").map((i) => (
                      editable && i.situacao === "nao_localizado"
                        ? <button key={i.campo} type="button" className={cn("rounded border px-1.5 py-0.5 hover:border-primary hover:text-primary", tone[i.situacao], mark?.campo === i.campo && "border-primary text-primary")}
                            title="Não localizado: clique para informar a página e o valor" onClick={() => setMark(i)}>{i.campo} ✎</button>
                        : <span key={i.campo} className={cn("rounded border px-1.5 py-0.5", tone[i.situacao])} title={label[i.situacao]}>{i.campo}</span>
                    ))}
                  </div>
                )}
              </div>
            );
          })}
        </div>
        {editable && c.nao_localizados > 0 && !mark && <p className="text-muted-foreground">Clique num item <b>não localizado</b> (✎) para apontar a página do processo onde ele está e digitar o valor.</p>}
        {mark && <ManualForm item={mark} job={job} onClose={() => setMark(null)} onDone={() => { setMark(null); onChanged(); }} />}
      </CardContent>
    </Card>
  );
}

/** Dado/documento não localizado pela leitura: a equipe aponta a página (e digita o valor). Entra como conferido. */
function ManualForm({ item, job, onClose, onDone }: { item: Coverage["itens"][number]; job: JobDetail; onClose: () => void; onDone: () => void }) {
  const files = job.arquivos.filter((f) => f.situacao === "LIDO");
  const [file, setFile] = useState(files[0]?.id ?? "");
  const [page, setPage] = useState("");
  const [end, setEnd] = useState("");
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(false);
  const isDoc = Boolean(item.tipo);
  const save = async () => {
    setBusy(true);
    try {
      await api(`leitura/leituras/${job.id}/manual`, { method: "POST", body: isDoc
        ? { arquivo: file, tipo: item.tipo, pagina: page, pagina_final: end || page }
        : { arquivo: file, chave: item.chave, pagina: page, valor: toIso(value) } });
      toast.success(isDoc ? "Páginas marcadas." : "Dado informado.");
      onDone();
    } catch (err) { toast.error((err as Error).message); } finally { setBusy(false); }
  };
  return (
    <div className="space-y-2 rounded-md border border-primary/40 bg-muted/30 p-2">
      <div className="font-semibold">{item.campo} — {isDoc ? "marcar as páginas onde está o documento" : "informar onde está e o valor"}</div>
      <div className="flex flex-wrap items-end gap-2">
        {files.length > 1 && (
          <FormField label="Arquivo"><Select className="h-8 text-xs" value={file} onChange={(e) => setFile(e.target.value)}>
            {files.map((f) => <option key={f.id} value={f.id}>{f.nome}</option>)}</Select></FormField>)}
        <FormField label={isDoc ? "Da página" : "Página"}><Input className="h-8 w-20 text-xs" inputMode="numeric" value={page} onChange={(e) => setPage(e.target.value.replace(/\D/g, ""))} /></FormField>
        {isDoc
          ? <FormField label="Até a página"><Input className="h-8 w-20 text-xs" inputMode="numeric" value={end} placeholder={page} onChange={(e) => setEnd(e.target.value.replace(/\D/g, ""))} /></FormField>
          : <FormField label="Valor (como está no documento)"><Input className="h-8 w-64 text-xs" value={value} onChange={(e) => setValue(item.chave?.includes("data") ? maskDate(e.target.value) : e.target.value)}
              placeholder={item.chave?.includes("data") ? "dd/mm/aaaa" : ""} inputMode={item.chave?.includes("data") ? "numeric" : undefined} /></FormField>}
        <Button size="sm" disabled={busy || !page || (!isDoc && !value.trim())} onClick={save}>{busy ? <Loader2 className="animate-spin" /> : <Check />} Gravar</Button>
        <Button size="sm" variant="ghost" onClick={onClose}>Cancelar</Button>
      </div>
    </div>
  );
}

/** Finalidade do processo: entra também na folha do SIST ou serve só para a Deliberação TCE-RJ 260. */
function PurposeBar({ job, canEdit, onChange }: { job: Job; canEdit: boolean; onChange: (v: "TCE_FOLHA" | "TCE" | "FOLHA") => void }) {
  const tce = job.finalidade === "TCE";
  return (
    <div className={cn("mt-1 flex flex-wrap items-center gap-2 rounded-md border px-3 py-2", tce ? "border-info-border bg-info-soft" : "bg-muted/30")}>
      <span className="font-semibold text-foreground">Finalidade:</span>
      {job.usa_folha ? (
        <div className="flex flex-wrap gap-1">
          {([["TCE_FOLHA", "Deliberação 260 + folha"], ["TCE", "Só Deliberação 260"], ["FOLHA", "Só folha"]] as const).map(([v, l]) => (
            <Button key={v} size="sm" variant={job.finalidade === v ? "default" : "outline"} className="h-7 text-xs"
              disabled={!canEdit || job.finalidade === v} onClick={() => onChange(v)}>{l}</Button>
          ))}
        </div>
      ) : <b>Só Deliberação 260</b>}
      <span className="text-muted-foreground">
        {tce ? "— os dados geram a Ficha FATIMA e o SalContr.txt; o benefício NÃO entra na folha do SIST (é pago por outro sistema)."
          : job.finalidade === "FOLHA" ? "— só os dados para implantar e pagar o benefício na folha do SIST; nada da Deliberação 260 é exigido."
            : "— os dados geram a Deliberação 260 e o benefício passa a ser pago pela folha do SIST."}
        {job.concession && " Já implantado: para mudar, use a tela da concessão."}
      </span>
    </div>
  );
}

export function JobView({ id, onChanged }: { id: string; onChanged: () => void }) {
  const { can } = useSession();
  const { data, error, mutate } = useSWR<JobDetail>(`leitura/leituras/${id}`, fetcher);
  const [viewer, setViewer] = useState<Viewer | null>(null);
  const [reading, setReading] = useState(false);
  const [mode, setMode] = useState<"topico" | "documento">("topico");
  const running = useRef(false);

  const runQueue = useCallback(async () => {
    if (running.current) return;
    running.current = true;
    setReading(true);
    try {
      for (;;) {
        const p = await api<Progress>(`leitura/leituras/${id}/ler`, { method: "POST", body: {} });
        await mutate();
        if (p.situacao !== "LENDO") { onChanged(); break; }
      }
    } catch (err) { toast.error((err as Error).message); } finally { running.current = false; setReading(false); }
  }, [id, mutate, onChanged]);

  useEffect(() => { if (data?.status === "LENDO" && can("concessao.leitura", "incluir")) runQueue(); }, [data?.status, runQueue, can]);
  useEffect(() => { setViewer(null); }, [id]);

  if (error) return <ErrorState error={error} />;
  if (!data) return <Card><CardContent className="p-6"><Loader2 className="animate-spin" /></CardContent></Card>;
  const p = data.andamento;
  const bar = p.motor === "LOCAL" && p.paginas ? (100 * p.paginas_lidas) / p.paginas : p.total ? (100 * p.lidos) / p.total : 0;
  const editable = data.status === "CONFERENCIA" && can("concessao.leitura", "editar");
  const pendingFields = data.arquivos.flatMap((f) => f.documentos.flatMap((d) => d.campos)).filter((c) => !c.confirmado && !c.ignorado);
  const pending = pendingFields.length;
  const validarTudo = async () => {
    const fracos = pendingFields.filter((c) => c.confianca !== "alta").length;
    const msg = `Validar ${pending} dado(s) ainda não conferido(s)?` + (fracos
      ? `\n\n${fracos} deles têm confiança MÉDIA ou BAIXA (a leitura pode ter errado). Confira esses antes, se puder.` : "")
      + "\n\nOs dados ignorados continuam ignorados. Fica registrado na auditoria.";
    if (!window.confirm(msg)) return;
    try {
      const r = await api<{ confirmados: number }>(`leitura/leituras/${id}/confirmar-tudo`, { method: "POST", body: {} });
      toast.success(`${r.confirmados} dado(s) validado(s).`); await mutate(); onChanged();
    } catch (err) { toast.error((err as Error).message); }
  };
  const act = async (path: string, body: object = {}) => {
    try { await api(`leitura/leituras/${id}/${path}`, { method: "POST", body }); await mutate(); onChanged(); } catch (err) { toast.error((err as Error).message); }
  };
  const showPage = (file: string, page: number, caixa?: number[] | null) => setViewer({ file, page, caixa });

  return (
    <div className={cn("grid gap-4", viewer && "2xl:grid-cols-2")}>
      <div className="min-w-0 space-y-4">
        <Card>
          <CardHeader className="flex-wrap gap-2"><CardTitle>{data.title}</CardTitle>
            <div className="flex items-center gap-2"><Badge variant={data.status === "APLICADO" ? "success" : data.status === "CONFERENCIA" ? "warning" : "info"}>{data.status_display}</Badge>
              {data.status !== "APLICADO" && data.status !== "DESCARTADO" && can("concessao.leitura", "editar") &&
                <Button size="sm" variant="ghost" onClick={() => act("descartar")}><Trash2 /> Descartar</Button>}</div>
          </CardHeader>
          <CardContent className="space-y-2 text-xs">
            <div className="h-2 overflow-hidden rounded-full bg-muted"><div className="h-full bg-primary transition-all" style={{ width: `${bar}%` }} /></div>
            <div className="flex flex-wrap gap-x-4 text-muted-foreground">
              <span>{p.lidos} de {p.total} arquivo(s) lido(s){p.erros ? ` · ${p.erros} com erro` : ""}{p.motor === "LOCAL" && p.paginas ? ` · ${p.paginas_lidas} de ${p.paginas} página(s)` : ""}</span>
              {p.motor === "LOCAL" ? <span>Leitura local: <b>sem custo</b></span>
                : <span>Custo estimado da leitura: <b>{usd(p.custo_estimado_usd)}</b> ({(p.tokens_entrada / 1000).toFixed(0)} mil tokens lidos)</span>}
              {reading && <span className="flex items-center gap-1 text-primary"><Loader2 className="h-3 w-3 animate-spin" /> lendo… {p.motor === "LOCAL" ? "(cada folha digitalizada leva de 10 a 40 s)" : "(cada arquivo leva de 20 s a 2 min)"}</span>}
            </div>
            {data.status === "LENDO" && !reading && <Button size="sm" onClick={runQueue}><RotateCcw /> Continuar leitura</Button>}
            <PurposeBar job={data} canEdit={can("concessao.leitura", "editar") && !data.concession && data.status !== "DESCARTADO"}
              onChange={(v) => act("finalidade", { finalidade: v })} />
          </CardContent>
        </Card>

        {data.deliberacao260 && data.status !== "LENDO" && data.finalidade !== "FOLHA" &&
          <CoverageCard c={data.deliberacao260} job={data} editable={editable} onChanged={() => mutate()} />}
        {data.conferencias.length > 0 && (
          <Card>
            <CardHeader><CardTitle>Conferências automáticas</CardTitle>
              {editable && pending > 0 && <Button size="sm" variant="outline" onClick={() => act("confirmar-alta")}><CheckCheck /> Confirmar os de confiança alta</Button>}</CardHeader>
            <CardContent className="space-y-1 text-xs">
              {data.conferencias.map((c, i) => (
                <div key={i} className={cn("flex items-start gap-2 rounded px-2 py-1", c.nivel === "erro" && "bg-critical-soft", c.nivel === "aviso" && "bg-warning-soft")}>
                  {c.nivel === "erro" ? <XCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-critical" /> : c.nivel === "aviso" ? <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-warning" /> : <CircleCheck className="mt-0.5 h-3.5 w-3.5 shrink-0 text-success" />}
                  <div><b>{c.titulo}</b>{c.detalhe && <> — {c.detalhe}</>}
                    {c.refs.length > 0 && <div className="flex flex-wrap gap-x-2 text-2xs">{c.refs.slice(0, 6).map((r, j) => (
                      <button key={j} type="button" className="text-primary underline" onClick={() => showPage(r.arquivo_id, r.pagina)}>{r.documento} p.{r.pagina}</button>))}</div>}
                  </div>
                </div>
              ))}
            </CardContent>
          </Card>
        )}

        {(data.status === "LENDO" || data.status === "CONFERENCIA") && <OrganizeCard job={data} onChanged={() => { mutate(); onChanged(); }} />}

        <Card>
          <CardHeader className="flex-wrap gap-2">
            <CardTitle>Dados lidos</CardTitle>
            {editable && pending > 0 && <Button size="sm" onClick={validarTudo} className="ml-auto"><CheckCheck /> Validar tudo ({pending})</Button>}
            <div className="flex rounded-md border p-0.5 text-xs">
              {([["topico", "Por tópico"], ["documento", "Por documento"]] as const).map(([v, l]) => (
                <button key={v} type="button" onClick={() => setMode(v)}
                  className={cn("rounded px-2.5 py-1", mode === v ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:text-foreground")}>{l}</button>))}
            </div>
          </CardHeader>
          {mode === "topico" && <TopicView job={data} editable={editable} onPage={showPage} onChanged={() => mutate()} />}
        </Card>

        {data.arquivos.map((f) => (
          <Card key={f.id}>
            <CardHeader className="flex-wrap gap-2">
              <CardTitle className="truncate">{f.nome}</CardTitle>
              <div className="flex items-center gap-2">
                {f.situacao === "PENDENTE" && <Badge variant="info">Na fila</Badge>}
                {f.situacao === "ERRO" && <Badge variant="critical">Erro</Badge>}
                {f.situacao !== "PENDENTE" && can("concessao.leitura", "incluir") && (data.status === "CONFERENCIA" || data.status === "LENDO") &&
                  <Button size="sm" variant="outline" title="Lê o arquivo de novo (as conferências feitas neste arquivo são refeitas)"
                    onClick={async () => { await act(`arquivo/${f.id}/reler`); runQueue(); }}><RotateCcw /> Ler de novo</Button>}
                <Button size="sm" variant="ghost" onClick={() => showPage(f.id, 1)}><Eye /> Ver PDF</Button>
              </div>
            </CardHeader>
            {f.erro && <CardContent className="pb-2 text-xs text-critical">{f.erro}</CardContent>}
            {mode === "documento" && f.documentos.map((d) => <DocBlock key={d.id} job={id} file={f.id} d={d} editable={editable} onPage={showPage} onChanged={() => mutate()} />)}
            {mode === "topico" && f.documentos.length > 0 && <CardContent className="pb-3 text-2xs text-muted-foreground">{f.documentos.length} documento(s) reconhecido(s) — os dados estão organizados por tópico acima.</CardContent>}
          </Card>
        ))}

        {editable && <ApplyCard job={data} pending={pending} onDone={() => { mutate(); onChanged(); }} />}
        {data.status === "APLICADO" && <AppliedCard job={data} />}
        {data.status === "APLICADO" && data.person && <ImplantCard job={data} onChanged={() => { mutate(); onChanged(); }} />}
      </div>
      {viewer && (
        <Card className="2xl:sticky 2xl:top-[calc(var(--topbar-height)+3.5rem)] 2xl:self-start">
          <CardHeader><CardTitle>Documento — página {viewer.page}</CardTitle><Button size="sm" variant="ghost" onClick={() => setViewer(null)}>Fechar</Button></CardHeader>
          {viewer.caixa ? (
            <div className="max-h-[calc(100vh-12rem)] overflow-auto border-t">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img alt="Trecho do documento com o dado destacado" className="w-full"
                src={`/api/backend/leitura/leituras/${id}/arquivo/${viewer.file}/pagina/${viewer.page}?caixa=${viewer.caixa.map((v) => v.toFixed(1)).join(",")}`} />
              <div className="p-2 text-2xs text-muted-foreground">O retângulo vermelho mostra de onde o dado foi lido. <button type="button" className="text-primary underline" onClick={() => setViewer({ ...viewer, caixa: null })}>Ver a página inteira</button></div>
            </div>
          ) : (
            <iframe key={`${viewer.file}-${viewer.page}`} title="Documento" className="h-[calc(100vh-12rem)] w-full border-t"
              src={`/api/backend/leitura/leituras/${id}/arquivo/${viewer.file}#page=${viewer.page}&zoom=page-width`} />
          )}
        </Card>
      )}
    </div>
  );
}

function DocBlock({ job, file, d, editable, onPage, onChanged }: { job: string; file: string; d: Doc; editable: boolean; onPage: (f: string, p: number, caixa?: number[] | null) => void; onChanged: () => void }) {
  const [show, setShow] = useState(d.uso !== "atividade");
  return (
    <div className="border-t">
      <div className="flex flex-wrap items-center gap-2 bg-muted/40 px-4 py-1.5 text-xs">
        <b>{d.tipo_display}</b><span className="text-muted-foreground">{d.titulo}</span>
        <button type="button" className="text-primary underline" onClick={() => onPage(file, d.pagina_inicial)}>p. {d.pagina_inicial}{d.pagina_final > d.pagina_inicial ? `–${d.pagina_final}` : ""}</button>
        {d.legibilidade !== "boa" && <Badge variant="warning">legibilidade {d.legibilidade}</Badge>}
        {d.uso === "atividade" && <Badge variant="neutral">época de atividade — só documento</Badge>}
        {d.manual && <Badge variant="info">marcado pela equipe</Badge>}
      </div>
      {d.observacoes && <div className="px-4 py-1 text-2xs text-muted-foreground">{d.observacoes}</div>}
      {d.uso === "atividade" && (
        <div className="flex flex-wrap items-center gap-2 bg-muted/30 px-4 py-1.5 text-2xs text-muted-foreground">
          <span>{d.uso_motivo}</span>
          <button type="button" className="text-primary underline" onClick={() => setShow((v) => !v)}>{show ? "esconder os dados" : "ver os dados lidos"}</button>
        </div>)}
      {show && d.campos.length > 0 && (
        <Table>
          <TableHeader><TableRow><TableHead className="w-1/4">Dado</TableHead><TableHead>Valor lido</TableHead><TableHead className="w-16">Pág.</TableHead><TableHead className="w-20">Confiança</TableHead><TableHead className="w-28" /></TableRow></TableHeader>
          <TableBody>{d.campos.map((c) => <FieldRow key={c.id} job={job} file={file} c={c} editable={editable} onPage={onPage} onChanged={onChanged} />)}</TableBody>
        </Table>
      )}
      {d.frequencia.length > 0 && <FreqTable job={job} file={file} d={d} editable={editable} onPage={onPage} onChanged={onChanged} />}
      {show && d.rubricas.length > 0 && <RubTable d={d} />}
    </div>
  );
}

function FreqTable({ job, file, d, editable, onPage, onChanged }: { job: string; file: string; d: Doc; editable: boolean; onPage: (f: string, p: number, caixa?: number[] | null) => void; onChanged: () => void }) {
  return (
    <div className="px-4 py-2">
      <div className="mb-1 text-2xs font-semibold uppercase text-muted-foreground">Frequência lida da certidão{editable ? " — corrija as células que não baterem com a página (clique no ano para ver)" : ""}</div>
      <Table>
        <TableHeader><TableRow><TableHead>Período</TableHead><TableHead className="text-right">Bruto</TableHead><TableHead className="text-right">Faltas</TableHead><TableHead className="text-right">Licenças</TableHead><TableHead className="text-right">Susp.</TableHead><TableHead className="text-right">Outras</TableHead><TableHead className="text-right">Líquido</TableHead></TableRow></TableHeader>
        <TableBody>{d.frequencia.map((r, i) => (
          <TableRow key={i} className={cn(r.corrigido && "bg-success-soft/40", r.suspeito && !r.corrigido && "bg-warning-soft")}
            title={r.suspeito && !r.corrigido ? "Leitura duvidosa: o sistema ajustou pelo valor mais provável. Confira com a página." : undefined}>
            <TableCell><button type="button" className="text-primary underline" onClick={() => onPage(file, r.pagina)}>{r.periodo}</button>
              {r.suspeito && !r.corrigido && editable && <ConfirmRow job={job} doc={d.id} index={i} value={r.bruto} onChanged={onChanged} />}</TableCell>
            {(["bruto", "faltas", "licencas", "suspensoes", "outras", "liquido"] as const).map((k) => (
              <TableCell key={k} className="text-right tabular">{editable
                ? <CellInput job={job} doc={d.id} index={i} column={k} value={r[k]} onChanged={onChanged} />
                : (r[k] ?? "—")}</TableCell>))}</TableRow>))}
          <TableRow><TableCell className="font-semibold">Soma</TableCell>{(["bruto", "faltas", "licencas", "suspensoes", "outras", "liquido"] as const).map((k) => <TableCell key={k} className="text-right font-semibold tabular">{d.frequencia.reduce((s, r) => s + (r[k] ?? 0), 0)}</TableCell>)}</TableRow>
        </TableBody>
      </Table>
    </div>
  );
}

function RubTable({ d }: { d: Doc }) {
  return (
    <div className="px-4 py-2">
      <div className="mb-1 text-2xs font-semibold uppercase text-muted-foreground">Rubricas — {d.tipo_display} p. {d.pagina_inicial}</div>
      <Table>
        <TableHeader><TableRow><TableHead>Código</TableHead><TableHead>Descrição</TableHead><TableHead>Natureza</TableHead><TableHead className="text-right">Valor</TableHead></TableRow></TableHeader>
        <TableBody>{d.rubricas.map((r, i) => (
          <TableRow key={i}><TableCell>{r.codigo}</TableCell><TableCell>{r.descricao}</TableCell><TableCell>{r.natureza}</TableCell><TableCell className="text-right tabular">{r.valor}</TableCell></TableRow>))}</TableBody>
      </Table>
    </div>
  );
}

// ------------------------------------------------------------------ conferência POR TÓPICO (os passos da Deliberação 260)
type Item = { file: string; d: Doc; c: Field };
const TOPICS: { n: number; t: string; hint: string }[] = [
  { n: 1, t: "Informações iniciais", hint: "Identificação do servidor, cargo, vínculo e dados do processo" },
  { n: 2, t: "Tempo de contribuição", hint: "Certidão de tempo, períodos e frequência ano a ano" },
  { n: 3, t: "Última remuneração", hint: "Contracheque da época de atividade (mês anterior à aposentadoria)" },
  { n: 4, t: "Salários de contribuição", hint: "Histórico das contribuições (importe a planilha no Passo 4)" },
  { n: 5, t: "Proventos", hint: "Memória de cálculo, valor fixado e contracheque de aposentado" },
  { n: 6, t: "Atos", hint: "Portaria, publicação e Tribunal de Contas" },
  { n: 7, t: "Acumulação", hint: "Declaração de (não) acumulação" },
  { n: 8, t: "Magistério", hint: "Declaração de regência / magistério" },
  { n: 9, t: "Documentos", hint: "Documentos reconhecidos no processo e suas páginas" },
  { n: 0, t: "Outros dados", hint: "Dados lidos que não entram na Deliberação 260 (certidões, dependentes...)" },
];

/** Mesmo dado com o mesmo valor em vários documentos = uma linha só (CPF repetido não polui a tela). */
function groupItems(list: Item[]): Item[][] {
  const norm = (c: Field) => `${c.chave}|${c.chave.endsWith("cpf") || c.chave.endsWith("matricula") || c.chave.endsWith("pis_pasep")
    ? c.valor.replace(/\D/g, "") : c.valor.trim().toUpperCase()}`;
  const groups = new Map<string, Item[]>();
  for (const it of list) {
    const k = norm(it.c);
    groups.set(k, [...(groups.get(k) ?? []), it]);
  }
  const order = Array.from(new Set(list.map((i) => i.c.chave)));
  return Array.from(groups.values()).sort((a, b) => order.indexOf(a[0].c.chave) - order.indexOf(b[0].c.chave));
}

function topicOf(d: Doc, c: Field): number {
  const k = c.chave;
  if (k.startsWith("ctc.")) return 2;
  if (k.startsWith("contracheque.")) return d.uso === "atividade" ? 3 : 5;
  if (k.startsWith("calculo.") || ["ato.valor_proventos", "ato.paridade", "ato.integralidade"].includes(k)) return 5;
  if (k.startsWith("ato.") || k.startsWith("publicacao.") || k.startsWith("tce.")) return 6;
  if (k.startsWith("declaracao.")) return 7;
  if (k.startsWith("regencia.")) return 8;
  if (k.startsWith("pessoa.") || k.startsWith("vinculo.") || k.startsWith("processo.") || k.startsWith("requerimento.")) return 1;
  return 0;
}

// ------------------------------------------------------------------ de onde vem cada dado (critério da equipe da PREVIBAM)
type Spec = { chave: string; rotulo?: string; fontes?: string[]; uso?: "atividade" | "inativo"; porDocumento?: boolean };
const ID_DOCS = ["RG_CPF", "CERTIDAO_CASAMENTO"];
const SPEC: Record<number, Spec[]> = {
  1: [
    { chave: "pessoa.nome", fontes: ["ATO"] }, { chave: "vinculo.cargo", fontes: ["ATO"] },
    { chave: "vinculo.matricula", fontes: ["ATO"] }, { chave: "vinculo.lotacao", fontes: ["ATO"] },
    { chave: "processo.numero", fontes: ["ATO"] }, { chave: "pessoa.cpf", fontes: ID_DOCS },
    { chave: "pessoa.rg_numero", fontes: ID_DOCS }, { chave: "pessoa.estado_civil", fontes: ["CERTIDAO_CASAMENTO"] },
    { chave: "pessoa.data_nascimento", fontes: ID_DOCS }, { chave: "vinculo.data_admissao", fontes: ["CONTRACHEQUE"] },
    { chave: "pessoa.pis_pasep", fontes: ["CONTRACHEQUE"] }, { chave: "requerimento.data", fontes: ["REQUERIMENTO"] },
  ],
  2: [
    { chave: "ctc.periodo_inicio", fontes: ["CTC"], porDocumento: true }, { chave: "ctc.periodo_fim", fontes: ["CTC"], porDocumento: true },
    { chave: "ctc.orgao_emissor", fontes: ["CTC"], porDocumento: true }, { chave: "ctc.regime_origem", fontes: ["CTC"], porDocumento: true },
  ],
  3: [
    { chave: "contracheque.competencia", rotulo: "Mês e ano da última remuneração (antes da inativação)", fontes: ["CONTRACHEQUE"], uso: "atividade" },
    { chave: "contracheque.total_proventos", rotulo: "Última remuneração na atividade", fontes: ["CONTRACHEQUE"], uso: "atividade" },
  ],
  5: [
    { chave: "ato.integralidade", fontes: ["ATO"] }, { chave: "ato.valor_proventos", fontes: ["ATO"] },
    { chave: "calculo.valor_total", fontes: ["MEMORIA_CALCULO"] },
    { chave: "contracheque.situacao", fontes: ["CONTRACHEQUE"], uso: "inativo" },
  ],
  6: [
    { chave: "ato.tipo_beneficio", fontes: ["ATO"] }, { chave: "ato.fundamentacao", fontes: ["ATO"] },
    { chave: "ato.data", fontes: ["ATO"] }, { chave: "ato.numero", fontes: ["ATO"] }, { chave: "ato.vigencia", fontes: ["ATO"] },
  ],
  7: [{ chave: "declaracao.acumula", fontes: ["DECLARACAO_ACUMULACAO"] }],
  8: [
    { chave: "regencia.periodo_inicio", fontes: ["DECLARACAO_REGENCIA"] }, { chave: "regencia.periodo_fim", fontes: ["DECLARACAO_REGENCIA"] },
    { chave: "regencia.total_dias", fontes: ["DECLARACAO_REGENCIA"] },
  ],
};
const DIGITS = ["cpf", "matricula", "pis_pasep", "rg_numero", "numero"];
const SPEC_LABEL: Record<string, string> = {
  "pessoa.nome": "Nome", "vinculo.cargo": "Cargo", "vinculo.matricula": "Matrícula", "vinculo.lotacao": "Lotação",
  "processo.numero": "Nº do processo", "pessoa.cpf": "CPF", "pessoa.rg_numero": "RG", "pessoa.estado_civil": "Estado civil",
  "pessoa.data_nascimento": "Data de nascimento", "vinculo.data_admissao": "Data de admissão / início do exercício",
  "pessoa.pis_pasep": "PIS/PASEP", "requerimento.data": "Data do requerimento", "ctc.periodo_inicio": "Início do período certificado",
  "ctc.periodo_fim": "Fim do período certificado", "ctc.orgao_emissor": "Órgão emissor", "ctc.regime_origem": "Regime de origem (RGPS ou RPPS)",
  "contracheque.competencia": "Competência", "contracheque.total_proventos": "Total de proventos", "ato.integralidade": "Integralidade",
  "ato.valor_proventos": "Valor dos proventos", "calculo.valor_total": "Total calculado", "contracheque.situacao": "Situação no contracheque",
  "ato.tipo_beneficio": "Benefício concedido", "ato.fundamentacao": "Fundamentação", "ato.data": "Data do ato", "ato.numero": "Nº do ato",
  "ato.vigencia": "Vigência do ato (data de validade)", "declaracao.acumula": "Acumula cargo/benefício?",
  "regencia.periodo_inicio": "Início da regência", "regencia.periodo_fim": "Fim da regência", "regencia.total_dias": "Total de dias de regência",
};
const DOC_LABEL: Record<string, string> = {
  ATO: "Ato de concessão (Portaria)", RG_CPF: "Identidade / CNH", CERTIDAO_CASAMENTO: "Certidão de casamento",
  CONTRACHEQUE: "Contracheque", REQUERIMENTO: "Requerimento", CTC: "CTC", MEMORIA_CALCULO: "Minuta / planilha de cálculo",
  DECLARACAO_ACUMULACAO: "Declaração de não acumulação", DECLARACAO_REGENCIA: "Declaração de regência / magistério",
};
const normValue = (chave: string, v: string) => (DIGITS.some((d) => chave.endsWith(d)) ? v.replace(/\D/g, "") : v.trim().toUpperCase());
const CONF_RANK: Record<string, number> = { alta: 0, media: 1, baixa: 2 };
const compKey = (v: string) => { const m = v.match(/(\d{1,2})\D(\d{4})/) ?? v.match(/(\d{4})-(\d{2})/); return m ? (m[2].length === 4 ? `${m[2]}${m[1].padStart(2, "0")}` : `${m[1]}${m[2]}`) : ""; };

/** Uma linha por dado: o valor do documento indicado na tabela (ou, se não houver, do melhor documento) e as cópias
 * dos outros documentos — iguais são confirmadas junto; diferentes aparecem como alternativa e são descartadas. */
type SpecRow = { key: string; rotulo: string; main: Item; others: Item[]; preferida: boolean; fontes: string[] };
function buildTopicRows(all: Item[]): { rows: Record<number, SpecRow[]>; missing: Record<number, Spec[]>; used: Set<string> } {
  const rows: Record<number, SpecRow[]> = {};
  const missing: Record<number, Spec[]> = {};
  const used = new Set<string>();
  const docOk = (it: Item, s: Spec) => !s.uso || (s.uso === "atividade") === (it.d.uso === "atividade");
  for (const [nTxt, specs] of Object.entries(SPEC)) {
    const n = Number(nTxt);
    for (const s of specs) {
      const cands = all.filter((it) => it.c.chave === s.chave && docOk(it, s));
      const rank = (it: Item) => {
        const i = (s.fontes ?? []).indexOf(it.d.tipo);
        return [i < 0 ? 99 : i, s.uso === "atividade" ? -Number(compKey(docCompetence(it.d, all)) || 0) : 0,
          it.c.ignorado ? 1 : 0, it.c.confirmado ? 0 : 1, CONF_RANK[it.c.confianca] ?? 3];
      };
      const sorted = [...cands].sort((a, b) => { const ra = rank(a), rb = rank(b); for (let k = 0; k < ra.length; k++) if (ra[k] !== rb[k]) return ra[k] - rb[k]; return 0; });
      if (s.porDocumento) {
        const preferred = sorted.filter((it) => (s.fontes ?? []).includes(it.d.tipo));
        for (const it of preferred) {
          used.add(it.c.id);
          (rows[n] ??= []).push({ key: `${s.chave}|${it.d.id}`, rotulo: s.rotulo ?? it.c.rotulo, main: it, others: [], preferida: true, fontes: s.fontes ?? [] });
        }
        if (!preferred.length) (missing[n] ??= []).push(s);
        continue;
      }
      if (!sorted.length) { (missing[n] ??= []).push(s); continue; }
      sorted.forEach((it) => used.add(it.c.id));
      const main = sorted[0];
      (rows[n] ??= []).push({ key: s.chave, rotulo: s.rotulo ?? main.c.rotulo, main, others: sorted.slice(1),
        preferida: !s.fontes || s.fontes.includes(main.d.tipo), fontes: s.fontes ?? [] });
    }
  }
  return { rows, missing, used };
}

/** Competência do contracheque (para escolher o último da atividade). */
function docCompetence(d: Doc, all: Item[]): string {
  return all.find((x) => x.d.id === d.id && x.c.chave === "contracheque.competencia")?.c.valor ?? "";
}

const rowPending = (r: SpecRow) => (!r.main.c.confirmado && !r.main.c.ignorado) || r.others.some((o) => !o.c.confirmado && !o.c.ignorado);

function TopicView({ job, editable, onPage, onChanged }: { job: JobDetail; editable: boolean; onPage: (f: string, p: number, caixa?: number[] | null) => void; onChanged: () => void }) {
  const docs = job.arquivos.flatMap((f) => f.documentos.map((d) => ({ file: f.id, d })));
  const all: Item[] = docs.flatMap(({ file, d }) => d.campos.map((c) => ({ file, d, c })));
  const { rows: specRows, missing, used } = buildTopicRows(all);
  const items: Record<number, Item[]> = {};  // demais dados (fora da tabela de origem): como antes, sem repetir valor igual
  for (const it of all) if (!used.has(it.c.id)) (items[topicOf(it.d, it.c)] ??= []).push(it);
  const pend = (n: number) => (specRows[n] ?? []).filter(rowPending).length
    + (items[n] ?? []).filter((i) => !i.c.confirmado && !i.c.ignorado).length;
  const extra = (n: number) => (n === 2 ? docs.filter((x) => x.d.frequencia.length).length
    : n === 3 || n === 5 ? docs.filter((x) => x.d.rubricas.length && (n === 3) === (x.d.uso === "atividade") && x.d.tipo === "CONTRACHEQUE").length
      : n === 4 ? docs.filter((x) => ["HISTORICO_CONTRIBUICOES", "FICHA_FINANCEIRA"].includes(x.d.tipo)).length : n === 9 ? docs.length : 0);
  const first = TOPICS.find((t) => pend(t.n) > 0)?.n ?? 1;
  const [open, setOpen] = useState<Record<number, boolean>>({ [first]: true });
  return (
    <div className="divide-y border-t">
      {TOPICS.map((t) => {
        const list = items[t.n] ?? [];
        const srows = specRows[t.n] ?? [];
        const miss = missing[t.n] ?? [];
        if (!list.length && !srows.length && !extra(t.n)) return null;
        const total = srows.length + groupItems(list).length;
        const p = pend(t.n);
        const isOpen = Boolean(open[t.n]);
        return (
          <section key={t.n}>
            <button type="button" onClick={() => setOpen((o) => ({ ...o, [t.n]: !o[t.n] }))}
              className="flex w-full items-center gap-3 px-4 py-2.5 text-left hover:bg-muted/40">
              <span className={cn("flex h-7 w-7 shrink-0 items-center justify-center rounded-full border-2 text-xs font-semibold",
                p ? "border-warning text-warning" : "border-success text-success")}>{t.n || "…"}</span>
              <span className="min-w-0 flex-1">
                <span className="block text-sm font-semibold">{t.t}</span>
                <span className="block truncate text-2xs text-muted-foreground">{t.hint}</span>
              </span>
              {total > 0 && (p ? <Badge variant="warning">{p} a conferir</Badge> : <Badge variant="success">{total} conferido(s)</Badge>)}
              <span className={cn("text-muted-foreground transition-transform", isOpen && "rotate-90")}>›</span>
            </button>
            {isOpen && (
              <div className="pb-2">
                {(list.length > 0 || srows.length > 0) && (
                  <Table>
                    <TableHeader><TableRow><TableHead className="w-1/4">Dado</TableHead><TableHead>Valor lido</TableHead><TableHead className="w-16">Pág.</TableHead><TableHead className="w-20">Confiança</TableHead><TableHead className="w-28" /></TableRow></TableHeader>
                    <TableBody>{srows.map((r) => {
                      const { file, c, d } = r.main;
                      const resolved = r.others.every((o) => o.c.confirmado || o.c.ignorado);
                      const merged = { ...c, rotulo: r.rotulo, confirmado: c.confirmado && resolved };
                      const fonteNome = (t: string) => DOC_LABEL[t] ?? all.find((x) => x.d.tipo === t)?.d.tipo_display ?? t;
                      const origem = `${d.tipo_display}${d.uso === "atividade" ? " (atividade)" : ""}`
                        + (r.preferida ? "" : ` — não achado em: ${r.fontes.map(fonteNome).join(", ")}`)
                        + (r.others.length ? ` · +${r.others.length} cópia(s) em outros documentos` : "");
                      const seen = new Set([normValue(c.chave, c.valor)]);
                      const alternativas = r.others.filter((o) => { const k = normValue(o.c.chave, o.c.valor); if (seen.has(k) || !k) return false; seen.add(k); return true; })
                        .map((o) => ({ valor: o.c.valor, onde: `${o.d.tipo_display} p.${o.c.pagina}` }));
                      return <FieldRow key={r.key} job={job.id} file={file} c={merged} editable={editable} onPage={onPage} onChanged={onChanged}
                        origem={origem} others={r.others.map((o) => o.c)} alternativas={alternativas} warnSource={!r.preferida} />;
                    })}
                    {groupItems(list).map((g) => {
                      const { file, c } = g[0];
                      const merged = { ...c, confirmado: g.every((x) => x.c.confirmado), ignorado: g.every((x) => x.c.ignorado) };
                      const origem = g.length === 1 ? `${g[0].d.tipo_display}${g[0].d.uso === "atividade" ? " (atividade)" : ""}`
                        : `em ${g.length} documentos: ${Array.from(new Set(g.map((x) => x.d.tipo_display))).slice(0, 3).join(", ")}${g.length > 3 ? "…" : ""} (p. ${g.map((x) => x.c.pagina).join(", ")})`;
                      return <FieldRow key={c.id} job={job.id} file={file} c={merged} editable={editable} onPage={onPage} onChanged={onChanged}
                        origem={origem} also={g.slice(1).map((x) => x.c.id)} />;
                    })}
                    {miss.map((m) => (
                      <TableRow key={`miss-${m.chave}`} className="text-muted-foreground"><TableCell className="text-xs">{m.rotulo ?? SPEC_LABEL[m.chave] ?? m.chave}</TableCell>
                        <TableCell colSpan={4} className="text-xs">não localizado{m.fontes?.length ? ` — puxar de: ${m.fontes.map((t) => DOC_LABEL[t] ?? t).join(", ")}` : ""}
                          {" "}<span className="text-2xs">(aponte a página em “Preparação para a Deliberação 260” › ✎)</span></TableCell></TableRow>))}
                    </TableBody>
                  </Table>)}
                {t.n === 2 && docs.filter((x) => x.d.frequencia.length).map((x) => <FreqTable key={x.d.id} job={job.id} file={x.file} d={x.d} editable={editable} onPage={onPage} onChanged={onChanged} />)}
                {(t.n === 3 || t.n === 5) && docs.filter((x) => x.d.tipo === "CONTRACHEQUE" && x.d.rubricas.length && (t.n === 3) === (x.d.uso === "atividade"))
                  .map((x) => <RubTable key={x.d.id} d={x.d} />)}
                {t.n === 4 && <p className="px-4 py-2 text-xs text-muted-foreground">Histórico das contribuições localizado em {docs.filter((x) => ["HISTORICO_CONTRIBUICOES", "FICHA_FINANCEIRA"].includes(x.d.tipo)).map((x) => `p. ${x.d.pagina_inicial}${x.d.pagina_final > x.d.pagina_inicial ? `–${x.d.pagina_final}` : ""}`).join(", ") || "—"}. Os valores mês a mês entram pela planilha no Passo 4 (o leitor não digita a tabela de salários).</p>}
                {t.n === 9 && (
                  <ul className="grid gap-x-4 px-4 py-2 text-xs sm:grid-cols-2">
                    {docs.map(({ file, d }) => (
                      <li key={d.id} className="flex items-center justify-between gap-2 border-b py-1">
                        <span className="truncate">{d.tipo_display}{d.uso === "atividade" && <span className="text-muted-foreground"> (atividade)</span>}
                          {d.legibilidade !== "boa" && <span className="text-warning"> · legibilidade {d.legibilidade}</span>}</span>
                        <button type="button" className="shrink-0 text-primary underline" onClick={() => onPage(file, d.pagina_inicial)}>p. {d.pagina_inicial}{d.pagina_final > d.pagina_inicial ? `–${d.pagina_final}` : ""}</button>
                      </li>))}
                  </ul>)}
              </div>)}
          </section>
        );
      })}
    </div>
  );
}

function ConfirmRow({ job, doc, index, value, onChanged }: { job: string; doc: string; index: number; value: number | null; onChanged: () => void }) {
  const confirm = async () => {
    try { await api(`leitura/leituras/${job}/linha`, { method: "POST", body: { documento: doc, indice: index, coluna: "bruto", valor: value ?? 0 } }); onChanged(); }
    catch (err) { toast.error((err as Error).message); }
  };
  return <button type="button" className="ml-2 rounded border border-warning-border px-1 text-2xs text-warning hover:bg-warning-soft" onClick={confirm} title="Os valores desta linha conferem com a página">confirmar</button>;
}

function CellInput({ job, doc, index, column, value, onChanged }: { job: string; doc: string; index: number; column: string; value: number | null; onChanged: () => void }) {
  const [v, setV] = useState(value === null ? "" : String(value));
  useEffect(() => setV(value === null ? "" : String(value)), [value]);
  const save = async () => {
    if (v === (value === null ? "" : String(value))) return;
    try { await api(`leitura/leituras/${job}/linha`, { method: "POST", body: { documento: doc, indice: index, coluna: column, valor: v } }); onChanged(); }
    catch (err) { toast.error((err as Error).message); }
  };
  return <Input className={cn("ml-auto h-7 w-16 text-right text-xs", value === null && "border-warning")} inputMode="numeric" value={v}
    onChange={(e) => setV(e.target.value.replace(/\D/g, ""))} onBlur={save} onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }} />;
}

function FieldRow({ job, file, c, editable, onPage, onChanged, origem, also = [], others, alternativas = [], warnSource = false }: {
  job: string; file: string; c: Field; editable: boolean; onPage: (f: string, p: number, caixa?: number[] | null) => void; onChanged: () => void;
  origem?: string; also?: string[]; others?: Field[]; alternativas?: { valor: string; onde: string }[]; warnSource?: boolean;
}) {
  const [value, setValue] = useState(toBr(c.valor));
  const [busy, setBusy] = useState(false);
  useEffect(() => setValue(toBr(c.valor)), [c.valor]);
  const send = async (body: object) => {
    setBusy(true);
    try {
      // linha agrupada: a mesma decisão vale para o dado repetido nos outros documentos
      const b = "valor" in body ? { ...body, valor: toIso(String((body as { valor: string }).valor)) } : body;
      if (others) {
        // dado da tabela de origem: decide a linha principal; cópias iguais são confirmadas e as diferentes descartadas
        const o = b as { valor?: string; confirmar?: boolean; ignorar?: boolean };
        const main = o.confirmar && c.ignorado ? { ...b, ignorar: false } : b;
        await api(`leitura/leituras/${job}/campo`, { method: "POST", body: { campo: c.id, ...main } });
        const final = normValue(c.chave, o.valor ?? c.valor);
        for (const x of others) {
          let act: object | null = null;
          if (o.ignorar === true) act = x.ignorado ? null : { ignorar: true };
          else if (o.ignorar === false || o.confirmar === false) act = null;
          else if (normValue(x.chave, x.valor) === final) act = x.confirmado && !x.ignorado ? null : { confirmar: true, ...(x.ignorado ? { ignorar: false } : {}) };
          else act = x.ignorado ? null : { ignorar: true };
          if (act) await api(`leitura/leituras/${job}/campo`, { method: "POST", body: { campo: x.id, ...act } });
        }
      } else {
        for (const campo of [c.id, ...also]) await api(`leitura/leituras/${job}/campo`, { method: "POST", body: { campo, ...b } });
      }
      onChanged();
    }
    catch (err) { toast.error((err as Error).message); } finally { setBusy(false); }
  };
  const changed = value !== toBr(c.valor);
  return (
    <TableRow className={cn(c.ignorado && "opacity-50", c.confirmado && !c.ignorado && "bg-success-soft/40")}>
      <TableCell className="text-xs" title={c.trecho && c.trecho !== c.valor ? `Trecho do documento: “${c.trecho}”` : undefined}>
        <div className="font-medium">{c.rotulo}</div>
        {origem ? <div className={cn("text-2xs", warnSource ? "text-warning" : "text-muted-foreground")}>{origem}</div>
          : c.trecho && c.trecho !== c.valor && <div className="text-2xs text-muted-foreground">“{c.trecho.slice(0, 80)}”</div>}</TableCell>
      <TableCell>{editable && !c.ignorado
        ? <Input className={cn("h-7 text-xs", changed && "border-warning")} value={value} onChange={(e) => setValue(e.target.value)}
            onBlur={() => { if (changed && !busy) send({ valor: value }); }}
            onKeyDown={(e) => { if (e.key === "Enter" && changed) send({ valor: value }); }} />
        : <span className="text-xs">{toBr(c.valor)}</span>}
        {c.original !== c.valor && !c.manual && <div className="text-2xs text-muted-foreground">lido: {toBr(c.original)}</div>}
        {c.manual && <div className="text-2xs text-info">informado pela equipe</div>}
        {c.ignorado && c.motivo && <div className="text-2xs text-muted-foreground">{c.motivo}</div>}
        {alternativas.map((a) => (
          <div key={a.valor} className="text-2xs text-warning">diferente em {a.onde}: <b>{toBr(a.valor)}</b>
            {editable && !c.ignorado && <button type="button" className="ml-1 text-primary underline" onClick={() => setValue(toBr(a.valor))}>usar este</button>}</div>))}</TableCell>
      <TableCell><button type="button" className="text-xs text-primary underline" title={c.caixa ? "Ver o trecho destacado" : "Ver a página"} onClick={() => onPage(file, c.pagina, c.caixa)}>{c.pagina}{c.caixa ? " 🔍" : ""}</button></TableCell>
      <TableCell><Badge variant={CONF[c.confianca]}>{c.confianca}</Badge></TableCell>
      <TableCell className="text-right">{editable && (
        <div className="flex justify-end gap-0.5">
          {changed ? <Button size="sm" disabled={busy} onClick={() => send({ valor: value })}>Salvar</Button> : !c.ignorado && (
            <Button size="icon" variant={c.confirmado ? "default" : "outline"} title={c.confirmado ? "Conferido" : "Confirmar"} disabled={busy} onClick={() => send({ confirmar: !c.confirmado })}><Check /></Button>)}
          <Button size="icon" variant="ghost" title={c.ignorado ? "Voltar a usar" : "Ignorar este dado"} disabled={busy} onClick={() => send({ ignorar: !c.ignorado })}>{c.ignorado ? <Undo2 /> : <XCircle />}</Button>
        </div>)}
      </TableCell>
    </TableRow>
  );
}

function ApplyCard({ job, pending, onDone }: { job: JobDetail; pending: number; onDone: () => void }) {
  const organs = useSWR<Paginated<{ id: string; name: string }>>("organs?page_size=200", fetcher);
  const ctcs = useMemo(() => job.arquivos.flatMap((f) => f.documentos.filter((d) => d.tipo === "CTC").map((d) => ({ d, file: f.nome }))), [job]);
  const hasSex = job.arquivos.some((f) => f.documentos.some((d) => d.campos.some((c) => c.chave === "pessoa.sexo" && !c.ignorado)));
  const [organ, setOrgan] = useState("");
  const [massa, setMassa] = useState("PREVIDENCIARIO");
  const [sexo, setSexo] = useState("");
  const [use, setUse] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const errors = job.conferencias.filter((c) => c.nivel === "erro").length;
  const apply = async () => {
    setBusy(true);
    try {
      await api(`leitura/leituras/${job.id}/aplicar`, { method: "POST", body: { orgao: organ || undefined, massa, sexo: sexo || undefined, ctc: use } });
      toast.success("Dados aplicados à Pasta do Servidor.");
      onDone();
    } catch (err) { toast.error((err as Error).message); } finally { setBusy(false); }
  };
  return (
    <Card>
      <CardHeader><CardTitle>Aplicar ao cadastro</CardTitle></CardHeader>
      <CardContent className="space-y-3 text-xs">
        <div className="grid gap-3 md:grid-cols-3">
          <FormField label="Órgão do vínculo" htmlFor="ap-organ" hint="Necessário para incluir o vínculo (se ainda não existir).">
            <Select id="ap-organ" value={organ} onChange={(e) => setOrgan(e.target.value)}><option value="">Não incluir vínculo</option>{organs.data?.results.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}</Select>
          </FormField>
          <FormField label="Massa (fundo)" htmlFor="ap-massa">
            <Select id="ap-massa" value={massa} onChange={(e) => setMassa(e.target.value)}><option value="PREVIDENCIARIO">Previdenciário</option><option value="FINANCEIRO">Financeiro</option><option value="COMPRA_VIDAS">Compra de Vidas</option></Select>
          </FormField>
          {!hasSex && <FormField label="Sexo (não consta dos documentos)" htmlFor="ap-sexo">
            <Select id="ap-sexo" value={sexo} onChange={(e) => setSexo(e.target.value)}><option value="">Selecione…</option><option value="F">Feminino</option><option value="M">Masculino</option></Select>
          </FormField>}
        </div>
        {ctcs.length > 0 && (
          <div className="space-y-1">
            <div className="font-semibold">Como usar cada CTC</div>
            {ctcs.map(({ d, file }) => (
              <div key={d.id} className="flex flex-wrap items-center gap-2">
                <span className="min-w-56 truncate">{file} — {d.campos.find((c) => c.chave === "ctc.orgao_emissor")?.valor || d.titulo}</span>
                <Select className="h-8 w-80" value={use[d.id] ?? "IGNORAR"} onChange={(e) => setUse((u) => ({ ...u, [d.id]: e.target.value }))}>
                  <option value="IGNORAR">Não usar</option>
                  <option value="AVERBACAO">Averbar (tempo de outro órgão / INSS)</option>
                  <option value="VINCULO">Frequência do próprio vínculo (lança as faltas)</option>
                </Select>
              </div>
            ))}
          </div>
        )}
        <p className="text-muted-foreground">Nada já cadastrado é sobrescrito: só campos vazios são completados e as diferenças ficam listadas. Os PDFs vão para os documentos da pessoa.</p>
        <Button onClick={apply} disabled={busy || pending > 0 || errors > 0}>{busy && <Loader2 className="animate-spin" />} Aplicar à Pasta do Servidor</Button>
        {(pending > 0 || errors > 0) && <span className="ml-2 text-warning">{pending > 0 ? `${pending} dado(s) sem conferência` : ""}{pending > 0 && errors > 0 ? " · " : ""}{errors > 0 ? `${errors} divergência(s) a resolver` : ""}</span>}
      </CardContent>
    </Card>
  );
}

function AppliedCard({ job }: { job: JobDetail }) {
  const labels: Record<string, string> = { pessoa: "Pessoa", vinculo: "Vínculo", averbacoes: "Averbações", frequencia: "Frequência", documentos: "Documentos anexados", divergencias: "Diferenças com o cadastro (não alteradas)" };
  return (
    <Card>
      <CardHeader><CardTitle>Aplicado ao cadastro{job.person_name ? ` — ${job.person_name}` : ""}</CardTitle></CardHeader>
      <Table><TableBody>
        {Object.entries(job.aplicado).filter(([, v]) => v.length).map(([k, v]) => (
          <TableRow key={k}><TableCell className="w-48 font-medium">{labels[k] ?? k}</TableCell><TableCell className="text-xs">{v.join(" · ")}</TableCell></TableRow>))}
        {Object.values(job.aplicado).every((v) => !v.length) && <EmptyRow cols={2} text="Nada aplicado." />}
      </TableBody></Table>
      {job.person && <CardContent className="pt-3"><a className="text-xs text-primary underline" href={`/cadastros/pessoas/${job.person}`}>Abrir a Pasta do Servidor</a> · Benefício já concedido? Implante-o no quadro abaixo. Pedido novo? Abra a concessão pelo Protocolo.</CardContent>}
    </Card>
  );
}
