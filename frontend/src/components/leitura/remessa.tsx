"use client";

/**
 * Remessa do TCE-RJ (Deliberação 260 / FATIMA) montada pela BUSCA nos documentos do servidor: o checklist mostra o que
 * o FATIMA pede; cada item tem uma busca pronta; o dado vem do resultado escolhido (nada é digitado) e guarda a origem.
 * Salários: linhas da ficha financeira viram a grade ano × mês do passo 4 e o SalContr.txt do "Importar Arquivos".
 */
import { useEffect, useMemo, useRef, useState } from "react";
import { maskByType, maskMonth } from "@/lib/mask";
import { useRouter } from "next/navigation";
import useSWR from "swr";
import { toast } from "sonner";
import { CheckCircle2, ChevronLeft, ChevronRight, Circle, Crop, Download, FileText, HelpCircle, FileSearch, Loader2, Maximize2, Plus, RefreshCw, Search, Upload, Wand2, X, ZoomIn, ZoomOut } from "lucide-react";

import { FormField } from "@/components/shared/form-field";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog, DialogBody, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input, Select } from "@/components/ui/input";
import { api, download, fetcher } from "@/lib/api";
import { formatCurrency } from "@/lib/format";
import { cn } from "@/lib/utils";

export type Origem = { arquivo: string; arquivo_nome: string; pagina: number; linha: number; caixa: number[] | null; trecho: string; por?: string; digitado?: boolean; selecionado?: boolean };
export type Item = { chave: string; rotulo: string; tipo: string; busca: string; obrigatorio: boolean; preenchido: boolean; opcoes?: string[] | null; sugestao?: string | null; aviso?: string | null; ajuda?: Ajuda | null;
  dado: null | (Origem & { valor?: string; texto?: string }) | (Origem & { valores: string[] })[] };
export type Ajuda = { o_que: string; por_que: string; onde: string; documentos: string[] };
export type Passo = { numero: number; titulo: string; itens: Item[]; feitos: number; total: number; completo: boolean };
type Celula = { competencia: string; valor: string | null; fontes: (Origem & { valor: string; lido: string; modo: string })[]; repetido: boolean; soma?: boolean; fora_do_padrao?: boolean } | null;
export type Grade = { anos: { ano: number; meses: Celula[] }[]; meses: number; total: string; media_simples: string; alertas: { tipo: string; texto: string }[] };
type Nivel = "BOA" | "MEDIA" | "RUIM";
type Qualidade = { nivel: Nivel | null; nivel_display?: string; risco?: string; paginas?: number; boas?: number; medias?: number; ruins?: number;
  arquivos: { arquivo: string; nome: string; nivel: Nivel; nivel_display: string; confianca: number; paginas: number; boas: number; medias: number; ruins: number; paginas_ruins: number[] }[] };
type Arquivo = { id: string; nome: string; paginas: number; documentos: { tipo: string; nome: string; de: number; ate: number }[] };
type Nav = { arquivos: Arquivo[]; onView: (v: Ver) => void };
export type Checklist = { arquivos?: Arquivo[]; passos: Passo[]; obrigatorios: number; preenchidos: number; indice: { arquivos: number; paginas: number; sem_indice: string[]; sem_indice_ids: string[] }; salarios: Grade; qualidade: Qualidade; concluida: { em: string; por: string } | null };
type Valor = { valor: string; texto: string; caixa: number[] };
type Hit = { arquivo: string; arquivo_nome: string; pagina: number; documento: string; tipo_documento: string; linha: number; trecho: string; seguinte: string;
  caixa: number[]; valores: Valor[]; ocr: boolean; numeros: string[]; preferido: boolean; legibilidade?: Nivel };
type Busca = { busca: string; total: number; resultados: Hit[] };
type Linha = { meses: { competencia: string; valor: string }[]; avisos: string[] };
export type Ver = { arquivo: string; pagina: number; caixa?: number[]; titulo: string };

export const MESES = ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez"];
export const br = (iso?: string) => (iso && /^\d{4}-\d{2}-\d{2}$/.test(iso) ? iso.split("-").reverse().join("/") : iso && /^\d{4}-\d{2}$/.test(iso) ? `${iso.slice(5)}/${iso.slice(0, 4)}` : iso ?? "");
export const showValue = (tipo: string, v?: string) => (tipo === "dinheiro" ? formatCurrency(v) : tipo === "cpf" && v ? v.replace(/(\d{3})(\d{3})(\d{3})(\d{2})/, "$1.$2.$3-$4") : br(v));

function highlight(text: string, q: string) {
  const terms = q.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().split(/\s+/).filter((t) => t.length >= 2);
  const plain = text.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
  const marks: [number, number][] = [];
  for (const t of terms) { let i = plain.indexOf(t); while (i >= 0) { marks.push([i, i + t.length]); i = plain.indexOf(t, i + 1); } }
  marks.sort((a, b) => a[0] - b[0]);
  const out: React.ReactNode[] = [];
  let pos = 0;
  marks.forEach(([s, e], k) => { if (s < pos) return; out.push(text.slice(pos, s), <mark key={k} className="rounded-sm bg-warning-soft px-0.5">{text.slice(s, e)}</mark>); pos = e; });
  out.push(text.slice(pos));
  return out;
}

export function RemessaTce({ jobId, onReread }: { jobId: string; onReread?: () => void }) {
  const router = useRouter();
  const [closing, setClosing] = useState<"concluir" | "reabrir" | null>(null);
  const base = `leitura/leituras/${jobId}`;
  const { data, mutate } = useSWR<Checklist>(`${base}/checklist`, fetcher);
  const [itemKey, setItemKey] = useState("servidor.nome");
  const [q, setQ] = useState("nome");
  const [query, setQuery] = useState({ q: "nome", item: "servidor.nome" });
  const [ver, setVer] = useState<Ver | null>(null);
  const item = useMemo(() => data?.passos.flatMap((p) => p.itens).find((i) => i.chave === itemKey), [data, itemKey]);
  const res = useSWR<Busca>(query.q ? `${base}/buscar?q=${encodeURIComponent(query.q)}&item=${query.item}` : null, fetcher);
  const choose = (i: Item) => { setItemKey(i.chave); if (i.busca) { setQ(i.busca); setQuery({ q: i.busca, item: i.chave }); } };
  const run = () => setQuery({ q, item: itemKey });
  if (!data) return <Loader2 className="animate-spin" />;
  const reindex = data.indice.sem_indice;
  const reread = async () => {
    try {
      for (const id of data.indice.sem_indice_ids) await api(`${base}/arquivo/${id}/reler`, { method: "POST" });
      toast.success("Lendo de novo os arquivos.");
      onReread?.();
    } catch (e) { toast.error((e as Error).message); }
  };
  const pct = data.obrigatorios ? Math.round((data.preenchidos / data.obrigatorios) * 100) : 0;
  const firstOf = (p: Passo) => p.itens.find((i) => !i.preenchido && i.tipo !== "documento") ?? p.itens.find((i) => i.tipo !== "documento");
  return (
    <div className="space-y-3">
      <Card className="space-y-3 p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="text-sm font-semibold">{pct === 100 ? "Checklist completo — pronto para gerar os arquivos" : "Checklist do FATIMA"}</div>
            <div className="text-xs text-muted-foreground">{data.indice.arquivos} documento(s) · {data.indice.paginas} página(s) prontas para a busca</div>
          </div>
          <div className="flex min-w-[220px] flex-1 items-center gap-3 sm:max-w-sm">
            <div className="h-2 flex-1 overflow-hidden rounded-full bg-muted"><div className={cn("h-full rounded-full transition-all", pct === 100 ? "bg-success" : "bg-primary")} style={{ width: `${pct}%` }} /></div>
            <span className="whitespace-nowrap text-xs font-medium tabular-nums">{data.preenchidos} de {data.obrigatorios}</span>
          </div>
          <MissingReportButton base={base} />
          {data.concluida
            ? <Button size="sm" variant="outline" onClick={() => setClosing("reabrir")}><RefreshCw /> Reabrir a remessa</Button>
            : <Button size="sm" onClick={() => setClosing("concluir")}><CheckCircle2 /> Concluir remessa</Button>}
        </div>
        <div className="flex flex-wrap gap-1.5">
          {data.passos.map((p) => {
            const it = firstOf(p);
            return (
              <button key={p.numero} type="button" disabled={!it} onClick={() => it && choose(it)}
                className={cn("flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs transition-colors hover:bg-muted",
                  p.completo ? "border-success-border bg-success-soft text-success" : "text-foreground")}>
                {p.completo ? <CheckCircle2 className="h-3.5 w-3.5" /> : <span className="flex h-4 w-4 items-center justify-center rounded-full bg-muted text-[10px] font-semibold">{p.numero}</span>}
                {p.titulo} <span className="tabular-nums text-muted-foreground">{p.feitos}/{p.total}</span>
              </button>);
          })}
        </div>
      </Card>
      {data.concluida && (
        <div className="flex flex-wrap items-center gap-2 rounded-md border border-success-border bg-success-soft p-3 text-sm text-success">
          <CheckCircle2 className="h-5 w-5" /> Remessa concluída em {new Date(data.concluida.em).toLocaleString("pt-BR")}{data.concluida.por ? ` por ${data.concluida.por}` : ""}.
          <span className="text-xs text-muted-foreground">Os dados ficam só para consulta e os arquivos continuam disponíveis. Para alterar, reabra.</span>
        </div>)}
      {closing && <CloseDialog base={base} mode={closing} faltam={data.obrigatorios - data.preenchidos} onClose={() => setClosing(null)}
        onDone={(m) => { setClosing(null); mutate(); onReread?.(); if (m === "concluir") router.push("/deliberacao260"); }} />}
      <QualityMeter q={data.qualidade} onView={setVer} />
      <ExportCard base={base} pronto={data.preenchidos === data.obrigatorios} />
      <PlanilhaCard base={base} fundamentacoes={data.passos.flatMap((p) => p.itens).find((i) => i.chave === "ato.fundamentacao_fatima")?.opcoes ?? []}
        escolhida={(data.passos.flatMap((p) => p.itens).find((i) => i.chave === "ato.fundamentacao_fatima")?.dado as { valor?: string } | null)?.valor ?? ""}
        onApplied={mutate} />
      {reindex.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-warning-border bg-warning-soft p-2 text-xs">
          <span>{reindex.length} arquivo(s) lido(s) antes da busca existir ({reindex.join(", ")}): leia de novo para poder buscar neles.</span>
          <Button size="sm" variant="outline" onClick={reread}><RefreshCw /> Ler de novo</Button>
        </div>)}
      <div className="grid gap-3 xl:grid-cols-[260px_minmax(0,1fr)_minmax(0,1fr)]">
        <Checklist data={data} current={itemKey} onPick={choose} />
        <div className="min-w-0 space-y-3">
          <Card className="space-y-2 p-3 text-xs">
            <div className="font-medium">{item ? <>Buscar: <span className="text-primary">{item.rotulo}</span></> : "Buscar nos documentos"}</div>
            {item?.ajuda && <HelpBox ajuda={item.ajuda} />}
            <div className="flex gap-2">
              <Input value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => e.key === "Enter" && run()} placeholder="Ex.: nascimento, portaria, previdência" aria-label="Buscar nos documentos" />
              <Button size="sm" onClick={run}><Search /> Buscar</Button>
            </div>
            {item && <Chosen item={item} base={base} onChanged={mutate} onView={setVer} ver={ver} />}
          </Card>
          {item?.tipo === "salarios"
            ? <SalaryHits res={res.data} loading={res.isLoading} q={query.q} base={base} onView={setVer} onChanged={mutate} />
            : <Hits res={res.data} loading={res.isLoading} q={query.q} item={item} base={base} onView={setVer} onChanged={mutate} />}
          {item?.tipo === "salarios" && <SalaryGrid grade={data.salarios} base={base} onView={setVer} onChanged={mutate} />}
        </div>
        <PageView base={base} ver={ver} pick={{ item: item ?? null, onChanged: mutate, onView: setVer }} nav={data.arquivos ? { arquivos: data.arquivos, onView: setVer } : undefined} />
      </div>
    </div>
  );
}

/** Relatório do que falta para gerar os arquivos da remessa (PDF). */
export function MissingReportButton({ base, variant = "outline" }: { base: string; variant?: "outline" | "default" }) {
  const [busy, setBusy] = useState(false);
  const go = async () => {
    setBusy(true);
    try { await download(`${base}/pendencias?formato=pdf`, "Relatorio_do_que_falta.pdf"); } catch (e) { toast.error((e as Error).message); } finally { setBusy(false); }
  };
  return <Button size="sm" variant={variant} disabled={busy} onClick={go} title="PDF com cada dado da remessa: consta, falta, conferir ou só se houver — e onde achar o que falta">
    {busy ? <Loader2 className="animate-spin" /> : <FileText />} Relatório do que falta (PDF)</Button>;
}

function Checklist({ data, current, onPick }: { data: Checklist; current: string; onPick: (i: Item) => void }) {
  return (
    <Card className="h-fit space-y-3 p-3 text-xs xl:sticky xl:top-28">
      {data.passos.map((p) => (
        <div key={p.numero}>
          <div className="mb-1 flex items-center justify-between border-b pb-1 font-medium">
            <span className="flex items-center gap-1.5">
              <span className={cn("flex h-5 w-5 items-center justify-center rounded-full text-[10px] font-semibold", p.completo ? "bg-success text-white" : "bg-muted")}>{p.completo ? "✓" : p.numero}</span>
              {p.titulo}
            </span>
            <span className={cn("text-2xs tabular-nums", p.completo ? "text-success" : "text-muted-foreground")}>{p.feitos}/{p.total}</span>
          </div>
          {p.itens.map((i) => (
            <div key={i.chave} className="group relative">
            <button type="button" disabled={i.tipo === "documento"} onClick={() => onPick(i)}
              aria-describedby={i.ajuda ? `ajuda-${i.chave}` : undefined}
              className={cn("flex w-full items-start gap-1.5 rounded px-1.5 py-1 text-left hover:bg-muted disabled:cursor-default disabled:hover:bg-transparent",
                current === i.chave && "bg-primary-soft text-primary")}>
              {i.preenchido ? <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-success" /> : <Circle className={cn("mt-0.5 h-3.5 w-3.5 shrink-0", i.obrigatorio ? "text-warning" : "text-muted-foreground")} />}
              <span className="min-w-0">{i.rotulo}{!i.obrigatorio && <span className="text-muted-foreground"> (se houver)</span>}
                {i.dado && !Array.isArray(i.dado) && <span className="block truncate text-2xs text-muted-foreground">{showValue(i.tipo, i.dado.valor)}</span>}
                {Array.isArray(i.dado) && i.dado.length > 0 && <span className="block text-2xs text-muted-foreground">{i.dado.length} linha(s)</span>}</span>
              {i.ajuda && <HelpCircle className="ml-auto mt-0.5 h-3.5 w-3.5 shrink-0 text-muted-foreground/50 group-hover:text-primary" aria-hidden />}
            </button>
            {i.ajuda && <HelpPop id={`ajuda-${i.chave}`} item={i} />}
            </div>))}
        </div>))}
    </Card>
  );
}

/** Origem do dado já escolhido: arquivo e página (ou "digitado"). */
function originOf(d: Item["dado"]): string {
  const o = Array.isArray(d) ? d[0] : d;
  if (!o) return "";
  if (o.digitado) return `digitado na tela${o.arquivo_nome ? ` (com ${o.arquivo_nome} · pág. ${o.pagina} aberta)` : ""}`;
  return o.arquivo_nome ? `${o.arquivo_nome} · pág. ${o.pagina}${o.selecionado ? " (área selecionada na página)" : ""}${Array.isArray(d) && d.length > 1 ? ` (e mais ${d.length - 1})` : ""}` : "";
}

export function HelpLines({ ajuda }: { ajuda: Ajuda }) {
  return (
    <dl className="space-y-1.5">
      <div><dt className="font-semibold text-foreground">O que é</dt><dd>{ajuda.o_que}</dd></div>
      <div><dt className="font-semibold text-foreground">Por que o FATIMA pede</dt><dd>{ajuda.por_que}</dd></div>
      <div><dt className="font-semibold text-foreground">Onde achar com segurança</dt><dd>{ajuda.onde}</dd></div>
      {ajuda.documentos.length > 0 && (
        <div><dt className="font-semibold text-foreground">A busca procura primeiro em</dt><dd>{ajuda.documentos.join(" · ")}</dd></div>)}
    </dl>
  );
}

/** Explicação ao passar o mouse (ou ao navegar com o teclado) no item do checklist. */
function HelpPop({ id, item }: { id: string; item: Item }) {
  const origem = originOf(item.dado);
  return (
    <div id={id} role="tooltip"
      className="pointer-events-none invisible absolute left-full top-0 z-50 ml-2 w-80 rounded-lg border bg-popover p-3 text-xs leading-relaxed text-muted-foreground opacity-0 shadow-lg transition-opacity delay-0 group-focus-within:visible group-focus-within:opacity-100 group-hover:visible group-hover:opacity-100 group-hover:delay-300">
      <div className="mb-1.5 font-semibold text-primary">{item.rotulo}{item.obrigatorio ? " · obrigatório" : " · se houver"}</div>
      <HelpLines ajuda={item.ajuda!} />
      {item.tipo !== "documento" && (
        <div className="mt-2 border-t pt-1.5">
          <span className="font-semibold text-foreground">{item.preenchido ? "Tirado de: " : "Situação: "}</span>
          {item.preenchido ? (origem || "preenchido") : "ainda não preenchido — clique para buscar nos documentos"}
        </div>)}
    </div>
  );
}

/** A mesma explicação fixa no quadro da busca do item escolhido (também serve em tela de toque). */
export function HelpBox({ ajuda }: { ajuda: Ajuda }) {
  return (
    <details className="rounded-md border border-primary/20 bg-primary-soft/40 p-2 text-muted-foreground" open>
      <summary className="flex cursor-pointer select-none items-center gap-1 font-medium text-primary"><HelpCircle className="h-3.5 w-3.5" /> O que é, por que e onde achar</summary>
      <div className="mt-1.5"><HelpLines ajuda={ajuda} /></div>
    </details>
  );
}

const PLACEHOLDER: Record<string, string> = { data: "dd/mm/aaaa", competencia: "mm/aaaa", dinheiro: "1.234,56", cpf: "000.000.000-00",
  numero: "ex.: 123/2025", texto: "digite o texto", linhas: "ex.: INSS 01/01/1990 a 31/12/1997 — 2.922 dias" };

/** A página está ruim e a busca não acha: digita (conferido pelo tipo; fica marcado como digitado). */
function TypeIn({ item, base, ver, onChanged }: { item: Item; base: string; ver: Ver | null; onChanged: () => void }) {
  const [v, setV] = useState(item.sugestao ?? "");
  const [busy, setBusy] = useState(false);
  useEffect(() => setV(item.sugestao ?? ""), [item.chave, item.sugestao]);
  const save = async () => {
    setBusy(true);
    try {
      await api(`${base}/digitar`, { method: "POST", body: { item: item.chave, valor: v, arquivo: ver?.arquivo, pagina: ver?.pagina } });
      toast.success(`${item.rotulo}: gravado (digitado).`);
      setV(""); onChanged();
    } catch (e) { toast.error((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <div className="flex flex-wrap items-center gap-2 border-t pt-2">
      {item.aviso && <p className="w-full rounded border border-warning/40 bg-warning-soft/40 p-1.5">{item.aviso}</p>}
      <span className="text-muted-foreground">{item.sugestao && v === item.sugestao ? "Padrão do RPPS (confira e grave):" : "Não achou? Digite:"}</span>
      {item.tipo === "opcao" ? (
        <Select value={v} onChange={(e) => setV(e.target.value)} className="h-8 min-w-0 flex-1"><option value="">Selecione</option>
          {(item.opcoes ?? []).map((o) => <option key={o} value={o}>{o}</option>)}</Select>
      ) : item.tipo === "sim_nao" ? (
        <Select value={v} onChange={(e) => setV(e.target.value)} className="h-8 w-40"><option value="">Selecione</option>
          <option value="SIM">{item.chave === "acumulacao" ? "Acumula" : "Sim"}</option><option value="NAO">{item.chave === "acumulacao" ? "Não acumula" : "Não"}</option></Select>
      ) : (
        <Input value={v} onChange={(e) => setV(maskByType(item.tipo, e.target.value))} onKeyDown={(e) => e.key === "Enter" && v && save()} placeholder={item.chave === "acumulacao.vinculos" ? "órgão | matrícula | município | cargo" : PLACEHOLDER[item.tipo] ?? ""}
          inputMode={item.tipo === "data" || item.tipo === "competencia" ? "numeric" : undefined} className="h-8 min-w-0 flex-1" aria-label={`Digitar ${item.rotulo}`} />
      )}
      <Button size="sm" variant="outline" disabled={!v || busy} onClick={save}>{busy ? <Loader2 className="animate-spin" /> : null} Gravar</Button>
      {ver && <span className="text-2xs text-muted-foreground">origem: {ver.titulo} pág. {ver.pagina}</span>}
    </div>
  );
}

function Chosen({ item, base, onChanged, onView, ver }: { item: Item; base: string; onChanged: () => void; onView: (v: Ver) => void; ver: Ver | null }) {
  const clear = (indice?: number) => api(`${base}/limpar-dado`, { method: "POST", body: { item: item.chave, indice } }).then(onChanged).catch((e) => toast.error((e as Error).message));
  if (item.tipo === "salarios") return <p className="text-muted-foreground">Busque na ficha financeira (ex.: “previdência”, “prev mun”, “vencimento”), marque as linhas e escolha se o valor é o desconto ou a própria base. Mês ilegível: digite na grade abaixo.</p>;
  const typeIn = <TypeIn item={item} base={base} ver={ver} onChanged={onChanged} />;
  if (!item.dado || (Array.isArray(item.dado) && !item.dado.length)) return <><p className="text-muted-foreground">Escolha o dado num dos resultados abaixo: clique no valor para usar.</p>{typeIn}</>;
  const rows = (Array.isArray(item.dado) ? item.dado : [item.dado]) as (Origem & { valor?: string; digitado?: boolean })[];
  return (
    <>
      <div className="space-y-1 rounded border border-success-border bg-success-soft p-2">
        {rows.map((d, k) => (
          <div key={k} className="flex items-start justify-between gap-2">
            <button type="button" className="min-w-0 text-left" disabled={!d.arquivo} onClick={() => d.arquivo && onView({ arquivo: d.arquivo, pagina: d.pagina, caixa: d.caixa ?? undefined, titulo: d.arquivo_nome })}>
              <b>{d.valor !== undefined ? showValue(item.tipo, d.valor) : d.trecho}</b>
              <span className="block truncate text-2xs text-muted-foreground">{d.digitado ? "digitado" : ""}{d.digitado && d.arquivo ? " · " : ""}{d.arquivo ? `${d.arquivo_nome} · pág. ${d.pagina}` : ""}{d.por ? ` · ${d.por}` : ""}</span>
            </button>
            <Button size="icon" variant="ghost" className="h-6 w-6" aria-label="Retirar" onClick={() => clear(Array.isArray(item.dado) ? k : undefined)}><X /></Button>
          </div>))}
      </div>
      {typeIn}
    </>
  );
}

function Hits({ res, loading, q, item, base, onView, onChanged }: { res?: Busca; loading: boolean; q: string; item?: Item; base: string; onView: (v: Ver) => void; onChanged: () => void }) {
  const use = async (h: Hit, v?: Valor) => {
    try {
      await api(`${base}/selecionar`, { method: "POST", body: { item: item?.chave, arquivo: h.arquivo, pagina: h.pagina, linha: h.linha, valor: v?.valor, texto: v?.texto, caixa: v?.caixa } });
      toast.success(`${item?.rotulo}: preenchido.`);
      onChanged();
    } catch (e) { toast.error((e as Error).message); }
  };
  if (loading) return <Loader2 className="animate-spin" />;
  if (!res) return null;
  return (
    <Card className="p-3 text-xs">
      <div className="mb-2 text-muted-foreground">{res.total} trecho(s) com “{res.busca}”{res.total > res.resultados.length ? ` (mostrando ${res.resultados.length})` : ""}</div>
      <div className="max-h-[60vh] space-y-1.5 overflow-y-auto pr-1 thin-scroll">
        {res.resultados.map((h, k) => (
          <div key={k} className={cn("rounded border p-2", h.preferido && "border-primary/30")}>
            <button type="button" className="w-full text-left" onClick={() => onView({ arquivo: h.arquivo, pagina: h.pagina, caixa: h.caixa, titulo: h.arquivo_nome })}>
              <div className="mb-0.5 flex flex-wrap items-center gap-1 text-2xs text-muted-foreground"><FileSearch className="h-3 w-3" /> {h.documento} · {h.arquivo_nome} · pág. {h.pagina}{h.ocr ? " · digitalizado" : ""}
                {h.legibilidade && <LevelDot nivel={h.legibilidade} />}</div>
              <div className="break-words">{highlight(h.trecho, q)}</div>
              {h.seguinte && <div className="break-words text-muted-foreground">{h.seguinte}</div>}
            </button>
            <div className="mt-1 flex flex-wrap gap-1">
              {item?.tipo === "linhas"
                ? <Button size="sm" variant="outline" className="h-6" onClick={() => use(h)}><Plus /> Incluir esta linha</Button>
                : h.valores.map((v, j) => <Button key={j} size="sm" variant="outline" className="h-6" onClick={() => use(h, v)}>Usar {showValue(item?.tipo ?? "", v.valor)}</Button>)}
              {item && item.tipo !== "linhas" && !h.valores.length && <span className="text-2xs text-muted-foreground">sem {item.tipo === "texto" ? "texto" : "valor do tipo pedido"} neste trecho</span>}
            </div>
          </div>))}
        {!res.resultados.length && <p className="text-muted-foreground">Nada encontrado. Tente outra palavra (sem acento também funciona).</p>}
      </div>
    </Card>
  );
}

function SalaryHits({ res, loading, q, base, onView, onChanged }: { res?: Busca; loading: boolean; q: string; base: string; onView: (v: Ver) => void; onChanged: () => void }) {
  const [marked, setMarked] = useState<Record<string, Hit>>({});
  const [preview, setPreview] = useState<Record<string, Linha>>({});
  const [busy, setBusy] = useState(false);
  useEffect(() => { setMarked({}); setPreview({}); }, [res]);
  const key = (h: Hit) => `${h.arquivo}:${h.pagina}:${h.linha}`;
  const toggle = async (h: Hit) => {
    const k = key(h);
    setMarked((m) => { const n = { ...m }; if (n[k]) delete n[k]; else n[k] = h; return n; });
    if (!preview[k]) {
      const r = await api<Linha>(`${base}/linha-tabela?arquivo=${h.arquivo}&pagina=${h.pagina}&linha=${h.linha}&q=${encodeURIComponent(q)}`).catch(() => null);
      if (r) setPreview((p) => ({ ...p, [k]: r }));
    }
  };
  const add = async (modo: "BASE" | "DESCONTO") => {
    setBusy(true);
    try {
      const r = await api<{ meses_incluidos: number; avisos: string[] }>(`${base}/salarios`, { method: "POST", body: { modo, linhas: Object.values(marked).map((h) => ({ arquivo: h.arquivo, pagina: h.pagina, linha: h.linha, busca: q })) } });
      toast.success(`${r.meses_incluidos} mês(es) na grade.`);
      r.avisos.slice(0, 4).forEach((a) => toast.warning(a));
      setMarked({}); onChanged();
    } catch (e) { toast.error((e as Error).message); } finally { setBusy(false); }
  };
  if (loading) return <Loader2 className="animate-spin" />;
  if (!res) return null;
  const n = Object.keys(marked).length;
  return (
    <Card className="space-y-2 p-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-muted-foreground">{res.total} linha(s) com “{res.busca}”. Marque as linhas da ficha que trazem o valor de cada mês.</span>
        <div className="flex gap-1">
          <Button size="sm" disabled={!n || busy} onClick={() => add("DESCONTO")} title="Base = desconto ÷ alíquota do servidor no mês (Arrecadação › Alíquotas)">Usar como desconto previdenciário</Button>
          <Button size="sm" variant="outline" disabled={!n || busy} onClick={() => add("BASE")}>Usar como base</Button>
        </div>
      </div>
      <div className="max-h-[50vh] space-y-1 overflow-y-auto pr-1 thin-scroll">
        {res.resultados.map((h) => {
          const k = key(h);
          const p = preview[k];
          return (
            <div key={k} className={cn("rounded border p-2", marked[k] && "border-primary bg-primary-soft")}>
              <div className="flex items-start gap-2">
                <input type="checkbox" className="mt-0.5" checked={!!marked[k]} onChange={() => toggle(h)} aria-label="Marcar linha" />
                <button type="button" className="min-w-0 flex-1 text-left" onClick={() => onView({ arquivo: h.arquivo, pagina: h.pagina, caixa: h.caixa, titulo: h.arquivo_nome })}>
                  <div className="flex items-center gap-1 text-2xs text-muted-foreground">{h.arquivo_nome} · pág. {h.pagina}{h.legibilidade && <LevelDot nivel={h.legibilidade} />}</div>
                  <div className="break-words">{highlight(h.trecho, q)}</div>
                </button>
              </div>
              {p && <div className="mt-1 text-2xs">{p.meses.length ? p.meses.map((m) => `${br(m.competencia)} ${formatCurrency(m.valor)}`).join(" · ") : "nenhum mês reconhecido"}{p.avisos.map((a) => <span key={a} className="block text-warning">{a}</span>)}</div>}
            </div>);
        })}
      </div>
    </Card>
  );
}

type Auto = { meses_incluidos: number; avisos: string[]; paginas: { arquivo: string; pagina: number; situacao: string }[]; matricula_sugerida: string; processo_sugerido: string };

export function SalaryGrid({ grade, base, onView, onChanged, simple = false, sugestao, typing = false, readOnly = false }: { grade: Grade; base: string; onView: (v: Ver) => void; onChanged: () => void;
  simple?: boolean; sugestao?: { matricula: string; processo: string }; typing?: boolean; readOnly?: boolean }) {
  const { data: organs } = useSWR<{ results: { id: string; name: string; sigfis_code: string }[] }>("organs?page_size=200", fetcher);
  const [orgao, setOrgao] = useState("");
  const [matricula, setMatricula] = useState(sugestao?.matricula ?? "");
  const [processo, setProcesso] = useState(sugestao?.processo ?? "");
  const [auto, setAuto] = useState<Auto | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (sugestao?.matricula && !matricula) setMatricula(sugestao.matricula); if (sugestao?.processo && !processo) setProcesso(sugestao.processo); }, [sugestao]); // eslint-disable-line react-hooks/exhaustive-deps
  const montar = async (substituir: boolean) => {
    setBusy(true);
    try {
      const r = await api<Auto>(`${base}/salarios/automatico`, { method: "POST", body: { substituir } });
      setAuto(r);
      if (r.matricula_sugerida && !matricula) setMatricula(r.matricula_sugerida);
      if (r.processo_sugerido && !processo) setProcesso(r.processo_sugerido);
      toast.success(`${r.meses_incluidos} mês(es) lidos das fichas.`);
      onChanged();
    } catch (e) { toast.error((e as Error).message); } finally { setBusy(false); }
  };
  const [editComp, setEditComp] = useState("");
  const qs = `orgao=${orgao}${simple ? `&matricula=${encodeURIComponent(matricula)}&processo=${encodeURIComponent(processo)}` : ""}`;
  const remove = (competencia: string, indice?: number) => api(`${base}/salarios/remover`, { method: "POST", body: { competencia, indice } }).then(onChanged).catch((e) => toast.error((e as Error).message));
  return (
    <Card className="space-y-2 p-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-medium">Grade do passo 4 do FATIMA — {grade.meses} mês(es) · média simples {formatCurrency(grade.media_simples)}</span>
        <div className="flex flex-wrap items-end gap-2">
          {typing ? <SalarySheet base={base} onChanged={onChanged} readOnly={readOnly} /> : (
          <Button size="sm" variant={grade.meses ? "outline" : "default"} disabled={busy} onClick={() => montar(!!grade.meses)}
            title="Lê todas as páginas das fichas: linhas de base de contribuição ou, sem elas, de desconto previdenciário (÷ alíquota da época)">
            {busy ? <Loader2 className="animate-spin" /> : <Wand2 />} {grade.meses ? "Ler de novo todas as fichas" : "Montar automaticamente com as fichas"}</Button>)}
          {simple && <FormField label="Matrícula"><Input className="h-8 w-28" value={matricula} onChange={(e) => setMatricula(e.target.value)} /></FormField>}
          {simple && <FormField label="Nº do processo na origem"><Input className="h-8 w-36" value={processo} onChange={(e) => setProcesso(e.target.value)} /></FormField>}
          <FormField label="Órgão (SIGFIS)">
            <Select value={orgao} onChange={(e) => setOrgao(e.target.value)} className="h-8">
              <option value="">Selecione</option>
              {organs?.results.filter((o) => o.sigfis_code).map((o) => <option key={o.id} value={o.sigfis_code}>{o.sigfis_code} — {o.name}</option>)}
            </Select>
          </FormField>
          <Button size="sm" disabled={!orgao || !grade.meses || (simple && (!matricula || !processo))} onClick={() => download(`${base}/salcontr?${qs}`, "SalContr.txt").catch((e) => toast.error((e as Error).message))}><Download /> SalContr.txt</Button>
        </div>
      </div>
      {auto && (
        <details className="rounded border p-2">
          <summary className="cursor-pointer">Leitura automática: {auto.meses_incluidos} mês(es) · {auto.paginas.filter((p) => p.situacao.startsWith("sem")).length} página(s) sem linha de previdência{auto.avisos.length ? ` · ${auto.avisos.length} aviso(s)` : ""}</summary>
          <ul className="mt-1 max-h-40 list-disc overflow-y-auto pl-4 thin-scroll">
            {auto.paginas.map((p, i) => <li key={i} className={p.situacao.startsWith("sem") ? "text-warning" : ""}>{p.arquivo} · pág. {p.pagina}: {p.situacao}</li>)}
            {auto.avisos.map((a, i) => <li key={`a${i}`} className="text-warning">{a}</li>)}
          </ul>
        </details>)}
      {!readOnly && <MonthTyping base={base} comp={editComp} onDone={() => { setEditComp(""); onChanged(); }} />}
      {grade.alertas.map((a, i) => <div key={i} className={cn("rounded px-2 py-1", a.tipo === "padrao" ? "bg-warning-soft text-warning" : "bg-muted")}>{a.texto}</div>)}
      <div className="overflow-x-auto">
        <table className="w-full min-w-[720px] text-2xs tabular-nums">
          <thead><tr className="text-muted-foreground"><th className="text-left">Ano</th>{MESES.map((m) => <th key={m} className="text-right">{m}</th>)}</tr></thead>
          <tbody>
            {grade.anos.map((a) => (
              <tr key={a.ano} className="border-t">
                <td className="py-1 font-medium">{a.ano}</td>
                {a.meses.map((c, i) => (
                  <td key={i} className={cn("py-1 text-right", c?.repetido && "text-critical", c?.fora_do_padrao && "bg-warning-soft")}>
                    {c?.valor ? (
                      <span className="group inline-flex items-center gap-0.5">
                        <button type="button" className={cn(c.fontes[0].digitado && "italic text-primary", c.soma && "underline decoration-dotted")}
                          title={`${c.fontes[0].digitado ? "digitado" : `${c.fontes[0].arquivo_nome} · pág. ${c.fontes[0].pagina}`}${c.fontes[0].modo === "DESCONTO" ? ` · desconto ${c.fontes[0].lido}` : ""}${c.soma ? ` · soma de ${c.fontes.length} folhas do mês` : c.repetido ? ` · ${c.fontes.length} fichas` : ""} · clique: ver a página; duplo clique: digitar`}
                          onDoubleClick={() => setEditComp(`${c.competencia.slice(5)}/${c.competencia.slice(0, 4)}`)}
                          onClick={() => c.fontes[0].arquivo ? onView({ arquivo: c.fontes[0].arquivo, pagina: c.fontes[0].pagina, caixa: c.fontes[0].caixa ?? undefined, titulo: c.fontes[0].arquivo_nome }) : setEditComp(`${c.competencia.slice(5)}/${c.competencia.slice(0, 4)}`)}>{Number(c.valor).toLocaleString("pt-BR", { minimumFractionDigits: 2 })}</button>
                        <button type="button" aria-label="Retirar" className="hidden text-muted-foreground group-hover:inline" onClick={() => remove(c.competencia, c.repetido ? 0 : undefined)}><X className="h-3 w-3" /></button>
                      </span>) : <button type="button" className="text-muted-foreground hover:text-primary" title="Digitar este mês" onClick={() => setEditComp(`${String(i + 1).padStart(2, "0")}/${a.ano}`)}>—</button>}
                  </td>))}
              </tr>))}
            {!grade.anos.length && <tr><td colSpan={13} className="py-3 text-center text-muted-foreground">{typing
              ? "Nenhum mês ainda. Baixe a planilha modelo (já vem com os meses esperados), preencha e importe — ou digite mês a mês acima."
              : "Busque na ficha financeira (ex.: “previdência”, “prev mun”) e marque as linhas."}</td></tr>}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

const ZOOMS = [1, 1.5, 2, 3, 4];

type Lido = { texto: string; caixa: number[]; via: string; sugestao: string; arquivo: string; pagina: number };
type Pick = { item: Item | null; onChanged: () => void; onView: (v: Ver) => void };

/** Página com o trecho marcado: recorte em volta do dado (ou a página inteira), com zoom e rolagem. Em "Selecionar na
 * página" a pessoa arrasta um retângulo sobre o dado; o sistema lê só a área e ela confere antes de usar. */
function Viewer({ base, ver, big = false, pick, nav }: { base: string; ver: Ver; big?: boolean; pick?: Pick; nav?: Nav }) {
  const [inteira, setInteira] = useState(false);
  const [z, setZ] = useState(big ? 1 : 1);
  const [sel, setSel] = useState(false);
  const [drag, setDrag] = useState<number[] | null>(null);
  const [lido, setLido] = useState<Lido | null>(null);
  const [valor, setValor] = useState("");
  const [busy, setBusy] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const img = useRef<HTMLImageElement>(null);
  const down = useRef(false);
  useEffect(() => { setZ(1); setSel(false); setDrag(null); setLido(null); }, [ver]);
  useEffect(() => {  // mantém o trecho no meio ao aproximar
    const el = box.current;
    if (el && !sel) { el.scrollLeft = (el.scrollWidth - el.clientWidth) / 2; el.scrollTop = inteira ? 0 : (el.scrollHeight - el.clientHeight) / 2; }
  }, [z, inteira, sel]);
  const full = inteira || sel;  // para selecionar, a página aparece inteira (a seleção vira coordenada da página)
  const width = Math.min(3200, Math.round((big ? 1800 : 1200) * z));
  const src = `/api/backend/${base}/arquivo/${ver.arquivo}/pagina/${ver.pagina}/?largura=${width}${ver.caixa ? `&caixa=${ver.caixa.join(",")}` : ""}${full ? "&inteira=1" : ""}`;
  const i = ZOOMS.indexOf(z);
  const item = pick?.item ?? null;
  const canPick = !!item && item.tipo !== "salarios" && item.tipo !== "documento";

  const at = (e: React.MouseEvent) => {
    const r = img.current!.getBoundingClientRect();
    return [Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)), Math.min(1, Math.max(0, (e.clientY - r.top) / r.height))];
  };
  const start = (e: React.MouseEvent) => { e.preventDefault(); down.current = true; const [x, y] = at(e); setDrag([x, y, x, y]); setLido(null); };
  const move = (e: React.MouseEvent) => { if (!down.current) return; const [x, y] = at(e); setDrag((d) => (d ? [d[0], d[1], x, y] : d)); };
  const end = async () => {
    if (!down.current || !drag) return;
    down.current = false;
    if (Math.abs(drag[2] - drag[0]) < 0.005 || Math.abs(drag[3] - drag[1]) < 0.003) { setDrag(null); return; }
    setBusy(true);
    try {
      const r = await api<Lido>(`${base}/regiao`, { method: "POST", body: { item: item?.chave, arquivo: ver.arquivo, pagina: ver.pagina, fracao: drag } });
      setLido(r);
      setValor(r.sugestao || "");
      if (!r.texto) toast.warning("Nada legível nessa área: selecione de novo, um pouco maior, ou digite o valor.");
    } catch (e) { toast.error((e as Error).message); setDrag(null); } finally { setBusy(false); }
  };
  const use = async () => {
    if (!lido || !item) return;
    setBusy(true);
    try {
      await api(`${base}/regiao/usar`, { method: "POST", body: { item: item.chave, arquivo: lido.arquivo, pagina: lido.pagina, caixa: lido.caixa, texto: lido.texto, valor } });
      toast.success(`${item.rotulo}: preenchido com a área selecionada (pág. ${lido.pagina}).`);
      pick?.onChanged();
      pick?.onView({ ...ver, caixa: lido.caixa });
      setSel(false); setDrag(null); setLido(null);
    } catch (e) { toast.error((e as Error).message); } finally { setBusy(false); }
  };
  const rect = drag && { left: `${Math.min(drag[0], drag[2]) * 100}%`, top: `${Math.min(drag[1], drag[3]) * 100}%`,
    width: `${Math.abs(drag[2] - drag[0]) * 100}%`, height: `${Math.abs(drag[3] - drag[1]) * 100}%` };

  return (
    <div className="space-y-2">
      {nav && <ProcessNav ver={ver} nav={nav} />}
      <div className="flex flex-wrap items-center gap-1">
        <Button size="icon" variant="outline" className="h-7 w-7" aria-label="Afastar" disabled={i <= 0} onClick={() => setZ(ZOOMS[i - 1])}><ZoomOut /></Button>
        <span className="w-12 text-center tabular-nums">{Math.round(z * 100)}%</span>
        <Button size="icon" variant="outline" className="h-7 w-7" aria-label="Aproximar" disabled={i >= ZOOMS.length - 1} onClick={() => setZ(ZOOMS[i + 1])}><ZoomIn /></Button>
        {!sel && <Button size="sm" variant="ghost" onClick={() => setInteira((v) => !v)}><RefreshCw /> {inteira ? "Só o trecho" : "Página inteira"}</Button>}
        {pick && (
          <Button size="sm" variant={sel ? "default" : "outline"} disabled={!canPick && !sel}
            title={canPick ? `Arraste o mouse sobre o dado na página para preencher "${item!.rotulo}"` : "Escolha antes um item do checklist (à esquerda)"}
            onClick={() => { setSel((v) => !v); setDrag(null); setLido(null); }}>
            <Crop /> {sel ? "Cancelar seleção" : "Selecionar na página"}
          </Button>)}
      </div>
      {sel && (
        <div className="rounded-md border border-primary/30 bg-primary-soft/40 p-2">
          {!lido && !busy && <>Arraste o mouse sobre o dado de <b className="text-primary">{item?.rotulo}</b> na página. O sistema lê só o que estiver dentro do retângulo.</>}
          {busy && !lido && <span className="flex items-center gap-1"><Loader2 className="h-3.5 w-3.5 animate-spin" /> Lendo a área selecionada…</span>}
          {lido && (
            <div className="space-y-1.5">
              <div className="text-muted-foreground">Texto lido ({lido.via}):</div>
              <pre className="max-h-28 overflow-auto whitespace-pre-wrap rounded border bg-background p-1.5 font-sans">{lido.texto || "— nada legível —"}</pre>
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-medium">{item?.rotulo}:</span>
                {item?.tipo === "opcao" && item.opcoes ? (
                  <Select value={valor} onChange={(e) => setValor(e.target.value)} className="h-8 min-w-0 flex-1" aria-label={`Valor de ${item.rotulo}`}>
                    <option value="">Selecione</option>
                    {item.opcoes.map((o) => <option key={o} value={o}>{o}</option>)}
                  </Select>
                ) : (
                  <Input value={valor} onChange={(e) => setValor(e.target.value)} onKeyDown={(e) => e.key === "Enter" && valor && use()}
                    placeholder={PLACEHOLDER[item?.tipo ?? ""] ?? ""} className="h-8 min-w-0 flex-1" aria-label={`Valor de ${item?.rotulo}`} />)}
                <Button size="sm" disabled={busy || (!valor && item?.tipo !== "linhas")} onClick={use}>{busy ? <Loader2 className="animate-spin" /> : <CheckCircle2 />} Usar</Button>
                <Button size="sm" variant="ghost" onClick={() => { setDrag(null); setLido(null); }}>Selecionar de novo</Button>
              </div>
              <div className="text-2xs text-muted-foreground">Confira e corrija o valor antes de usar. A origem (arquivo, página e área) fica guardada.</div>
            </div>)}
        </div>)}
      <div ref={box} className={cn("overflow-auto rounded border bg-white thin-scroll", big ? "max-h-[78vh]" : "max-h-[70vh]")}>
        <div className="relative" style={{ width: `${z * 100}%` }}>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img ref={img} src={src} alt={`Página ${ver.pagina}`} className="block w-full max-w-none select-none" draggable={false} />
          {sel && (
            <div className="absolute inset-0 cursor-crosshair" onMouseDown={start} onMouseMove={move} onMouseUp={end} onMouseLeave={end}>
              {rect && <div className="absolute border-2 border-primary bg-primary/10" style={rect} />}
            </div>)}
        </div>
      </div>
    </div>
  );
}

/** Navegação pelo PROCESSO INTEIRO: arquivo, página anterior/seguinte, ir para a página e sumário dos documentos
 * reconhecidos na leitura (pula direto para o contracheque, a ficha financeira...). */
function ProcessNav({ ver, nav }: { ver: Ver; nav: Nav }) {
  const arq = nav.arquivos.find((a) => a.id === ver.arquivo);
  const [goto, setGoto] = useState(String(ver.pagina));
  useEffect(() => { setGoto(String(ver.pagina)); }, [ver]);
  if (!arq) return null;
  const total = arq.paginas;
  const go = (a: Arquivo, n: number) => nav.onView({ arquivo: a.id, pagina: Math.min(a.paginas, Math.max(1, n)), titulo: a.nome });
  const here = arq.documentos.filter((d) => d.de <= ver.pagina && ver.pagina <= d.ate);
  const docs = nav.arquivos.flatMap((a) => a.documentos.map((d) => ({ ...d, a })));
  const key = (d: { a: Arquivo; de: number; tipo: string }) => `${d.a.id}|${d.de}|${d.tipo}`;
  return (
    <div className="space-y-1.5 rounded-md border bg-muted/40 p-2">
      <div className="flex flex-wrap items-center gap-1">
        {nav.arquivos.length > 1 && (
          <Select value={arq.id} onChange={(e) => { const a = nav.arquivos.find((x) => x.id === e.target.value); if (a) go(a, 1); }}
            className="h-7 w-auto max-w-[12rem] text-xs" aria-label="Arquivo do processo">
            {nav.arquivos.map((a) => <option key={a.id} value={a.id}>{a.nome}</option>)}
          </Select>)}
        <Button size="icon" variant="outline" className="h-7 w-7" aria-label="Página anterior" disabled={ver.pagina <= 1} onClick={() => go(arq, ver.pagina - 1)}><ChevronLeft /></Button>
        <span className="tabular-nums">pág.</span>
        <Input value={goto} onChange={(e) => setGoto(e.target.value.replace(/\D/g, ""))} onFocus={(e) => e.target.select()}
          onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
          onBlur={() => { if (goto && Number(goto) !== ver.pagina) go(arq, Number(goto)); else setGoto(String(ver.pagina)); }}
          className="h-7 w-12 px-1 text-center text-xs tabular-nums" aria-label="Ir para a página" />
        <span className="tabular-nums">de {total}</span>
        <Button size="icon" variant="outline" className="h-7 w-7" aria-label="Próxima página" disabled={ver.pagina >= total} onClick={() => go(arq, ver.pagina + 1)}><ChevronRight /></Button>
        {docs.length > 0 && (
          <Select value="" onChange={(e) => { const d = docs.find((x) => key(x) === e.target.value); if (d) go(d.a, d.de); }}
            className="h-7 min-w-0 flex-1 text-xs" aria-label="Ir para um documento do processo">
            <option value="">Ir para o documento… ({docs.length})</option>
            {docs.map((d) => <option key={key(d)} value={key(d)}>{d.nome} — {d.de === d.ate ? `pág. ${d.de}` : `págs. ${d.de} a ${d.ate}`}{nav.arquivos.length > 1 ? ` (${d.a.nome})` : ""}</option>)}
          </Select>)}
      </div>
      <div className="flex items-center gap-1 text-2xs text-muted-foreground">
        <FileText className="h-3 w-3 shrink-0" />
        {here.length ? <>Você está em: <b className="text-foreground">{here.map((d) => `${d.nome} (${d.de === d.ate ? `pág. ${d.de}` : `págs. ${d.de} a ${d.ate}`})`).join(" · ")}</b></>
          : "Página sem documento reconhecido pela leitura."}
      </div>
    </div>
  );
}

function PageView({ base, ver, pick, nav }: { base: string; ver: Ver | null; pick?: Pick; nav?: Nav }) {
  const [big, setBig] = useState(false);
  if (!ver) {
    const first = nav?.arquivos[0];
    return (
      <Card className="hidden h-fit space-y-2 p-3 text-xs text-muted-foreground xl:block">
        <p>Clique num resultado para ver a página com o trecho marcado.</p>
        {first && <Button size="sm" variant="outline" onClick={() => nav!.onView({ arquivo: first.id, pagina: 1, titulo: first.nome })}><FileText /> Ver o processo inteiro</Button>}
      </Card>);
  }
  return (
    <Card className="h-fit space-y-2 p-3 text-xs xl:sticky xl:top-28">
      <div className="flex items-center justify-between gap-2">
        <span className="truncate">{ver.titulo} · pág. {ver.pagina}</span>
        <Button size="sm" variant="outline" onClick={() => setBig(true)}><Maximize2 /> Ampliar</Button>
      </div>
      <Viewer base={base} ver={ver} pick={pick} nav={nav} />
      {big && (
        <Dialog open onOpenChange={(v) => !v && setBig(false)}>
          <DialogContent size="xl" className="max-w-[95vw]">
            <DialogHeader><DialogTitle>{ver.titulo} · pág. {ver.pagina}</DialogTitle></DialogHeader>
            <DialogBody className="text-xs"><Viewer base={base} ver={ver} big pick={pick} nav={nav} /></DialogBody>
          </DialogContent>
        </Dialog>)}
    </Card>
  );
}

/** Só o arquivo de Salários de Contribuição: envia as fichas financeiras, o sistema lê e monta a grade sozinho. */
/** Planilha Excel de salários (modo digitação): modelo com os meses esperados → importação para a grade (tudo ou nada). */
function SalarySheet({ base, onChanged, readOnly }: { base: string; onChanged: () => void; readOnly?: boolean }) {
  const ref = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const send = async (f?: File) => {
    if (!f) return;
    setBusy(true);
    try {
      const fd = new FormData();
      fd.append("arquivo", f);
      const res = await fetch(`/api/backend/${base}/salarios/planilha`, { method: "POST", body: fd, credentials: "same-origin" });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail || "Falha ao importar a planilha.");
      toast.success(`${body.importados} mês(es) importado(s) da planilha.`);
      onChanged();
    } catch (e) { toast.error((e as Error).message, { duration: 12000 }); } finally { setBusy(false); if (ref.current) ref.current.value = ""; }
  };
  return (
    <>
      <Button size="sm" variant="outline" onClick={() => download(`${base}/salarios/modelo`, "Planilha_de_salarios.xlsx").catch((e) => toast.error((e as Error).message))}
        title="Planilha Excel com os meses esperados já listados (do ingresso, ou 07/1994, até o mês anterior à aposentadoria)"><Download /> Baixar planilha modelo</Button>
      {!readOnly && <>
        <input ref={ref} type="file" accept=".xlsx" className="hidden" onChange={(e) => send(e.target.files?.[0])} />
        <Button size="sm" disabled={busy} onClick={() => ref.current?.click()}>{busy ? <Loader2 className="animate-spin" /> : <Upload />} Importar planilha</Button>
      </>}
    </>
  );
}

export function SalaryOnlyUpload() {
  const router = useRouter();
  const ref = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const send = async () => {
    const files = Array.from(ref.current?.files ?? []);
    if (!files.length) { toast.error("Selecione as fichas financeiras (PDF)."); return; }
    setBusy(true);
    try {
      const fd = new FormData();
      fd.append("titulo", `Salários de contribuição — ${files[0].name.replace(/\.pdf$/i, "")}`);
      files.forEach((f) => fd.append("arquivos", f));
      const res = await fetch("/api/backend/leitura/leituras", { method: "POST", body: fd, credentials: "same-origin" });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail || "Falha ao enviar os arquivos.");
      router.push(`/deliberacao260/salarios/${body.id}`);
    } catch (e) { toast.error((e as Error).message); setBusy(false); }
  };
  return (
    <Card className="space-y-2 p-3 text-xs">
      <div className="font-medium">Só o arquivo de Salários de Contribuição</div>
      <p className="text-muted-foreground">Envie as fichas financeiras do servidor. O sistema lê todas as páginas, monta a grade ano × mês e gera o SalContr.txt para o Importar Arquivos do FATIMA.</p>
      <input ref={ref} type="file" accept=".pdf" multiple className="w-full text-xs" />
      <Button size="sm" disabled={busy} onClick={send}>{busy ? <Loader2 className="animate-spin" /> : <Upload />} Enviar fichas</Button>
    </Card>
  );
}

type Progress = { total: number; lidos: number; paginas: number; paginas_lidas: number; situacao: string };

export function SalaryOnly({ jobId }: { jobId: string }) {
  const base = `leitura/leituras/${jobId}`;
  const job = useSWR<{ title: string; status: string }>(base, fetcher);
  const { data, mutate } = useSWR<Checklist>(job.data && job.data.status !== "LENDO" ? `${base}/checklist` : null, fetcher);
  const [prog, setProg] = useState<Progress | null>(null);
  const [ver, setVer] = useState<Ver | null>(null);
  const [sug, setSug] = useState<{ matricula: string; processo: string } | undefined>();
  const started = useRef(false);
  useEffect(() => {
    if (!job.data || job.data.status !== "LENDO" || started.current) return;
    started.current = true;
    (async () => {
      for (;;) {
        try {
          const p = await api<Progress>(`${base}/ler`, { method: "POST" });
          setProg(p);
          if (p.situacao !== "LENDO") break;
        } catch (e) { toast.error((e as Error).message); break; }
      }
      await job.mutate();
      try {  // leitura terminada: monta a grade sozinho
        const r = await api<Auto>(`${base}/salarios/automatico`, { method: "POST", body: { substituir: true } });
        setSug({ matricula: r.matricula_sugerida, processo: r.processo_sugerido });
        toast.success(`${r.meses_incluidos} mês(es) lidos das fichas.`);
      } catch (e) { toast.error((e as Error).message); }
      mutate();
    })();
  }, [job.data]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!job.data) return <Loader2 className="animate-spin" />;
  if (job.data.status === "LENDO" || !data) {
    const pct = prog && prog.paginas ? Math.round((prog.paginas_lidas / prog.paginas) * 100) : 0;
    return (
      <Card className="space-y-2 p-4 text-sm">
        <div className="flex items-center gap-2"><Loader2 className="animate-spin" /> Lendo as fichas financeiras… {prog ? `${prog.paginas_lidas} de ${prog.paginas} página(s)` : ""}</div>
        <div className="h-2 rounded bg-muted"><div className="h-2 rounded bg-primary transition-all" style={{ width: `${pct}%` }} /></div>
        <p className="text-xs text-muted-foreground">Páginas digitalizadas levam alguns segundos cada. Pode deixar esta tela aberta.</p>
      </Card>);
  }
  return (
    <div className="space-y-3">
      <div className="grid gap-3 xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <div className="min-w-0 space-y-3">
          <QualityMeter q={data.qualidade} onView={setVer} />
          <SalaryGrid grade={data.salarios} base={base} onView={setVer} onChanged={mutate} simple sugestao={sug} />
          <ManualSalarySearch base={base} onView={setVer} onChanged={mutate} />
        </div>
        <PageView base={base} ver={ver} nav={data.arquivos ? { arquivos: data.arquivos, onView: setVer } : undefined} />
      </div>
    </div>
  );
}

/** Página que a leitura automática não reconheceu: a pessoa busca a linha e marca. */
function ManualSalarySearch({ base, onView, onChanged }: { base: string; onView: (v: Ver) => void; onChanged: () => void }) {
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const res = useSWR<Busca>(query ? `${base}/buscar?q=${encodeURIComponent(query)}&item=salarios` : null, fetcher);
  return (
    <div className="space-y-2">
      <Card className="flex gap-2 p-3 text-xs">
        <Input value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => e.key === "Enter" && setQuery(q)} placeholder="Faltou algum mês? Busque a linha na ficha (ex.: previdência, prev mun, INSS)" aria-label="Buscar linha da ficha" />
        <Button size="sm" onClick={() => setQuery(q)}><Search /> Buscar</Button>
      </Card>
      {query && <SalaryHits res={res.data} loading={res.isLoading} q={query} base={base} onView={onView} onChanged={onChanged} />}
    </div>
  );
}


/** Mês digitado na grade (ficha ilegível): substitui o que havia; vazio apaga o mês. */
function MonthTyping({ base, comp, onDone }: { base: string; comp: string; onDone: () => void }) {
  const [c, setC] = useState(comp);
  const [v, setV] = useState("");
  const [modo, setModo] = useState("BASE");
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (comp) setC(comp); }, [comp]);
  const save = async () => {
    setBusy(true);
    try {
      await api(`${base}/salarios/mes`, { method: "POST", body: { competencia: c, valor: v, modo } });
      toast.success(v ? `${c}: gravado (digitado).` : `${c}: mês retirado.`);
      setV(""); onDone();
    } catch (e) { toast.error((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <div className="flex flex-wrap items-end gap-2 rounded border border-dashed p-2">
      <span className="self-center text-muted-foreground">Digitar um mês:</span>
      <FormField label="Mês/ano"><Input className="h-8 w-24" value={c} onChange={(e) => setC(maskMonth(e.target.value))} placeholder="mm/aaaa" inputMode="numeric" maxLength={7} /></FormField>
      <FormField label="Valor"><Input className="h-8 w-28" value={v} onChange={(e) => setV(e.target.value)} onKeyDown={(e) => e.key === "Enter" && c && save()} placeholder="1.234,56" /></FormField>
      <FormField label="O valor é">
        <Select className="h-8" value={modo} onChange={(e) => setModo(e.target.value)}><option value="BASE">a base de contribuição</option><option value="DESCONTO">o desconto (÷ alíquota)</option></Select>
      </FormField>
      <Button size="sm" variant="outline" disabled={!c || busy} onClick={save}>{busy && <Loader2 className="animate-spin" />} {v ? "Gravar" : "Retirar o mês"}</Button>
    </div>
  );
}


type Previa = { contagem: Record<string, number>; avisos: string[]; resumo: string; matricula: string; processo: string };
const FILE_LABEL: Record<string, string> = { "SalContr.txt": "Salário Contribuição", "UltRemun.txt": "Última Remuneração",
  "Provento.txt": "Proventos", "TempServAntes.txt": "Tempo Serviço Contribuição" };

/** Gerar os arquivos do "Importar Arquivos" do FATIMA (ZIP) + o resumo do passo 1, que é digitado no FATIMA. */
export function ExportCard({ base, pronto }: { base: string; pronto: boolean }) {
  const { data: organs } = useSWR<{ results: { id: string; name: string; sigfis_code: string }[] }>("organs?page_size=200", fetcher);
  const [orgao, setOrgao] = useState("");
  const [matricula, setMatricula] = useState("");
  const [processo, setProcesso] = useState("");
  const [previa, setPrevia] = useState<Previa | null>(null);
  const [busy, setBusy] = useState(false);
  const qs = () => `orgao=${orgao}&matricula=${encodeURIComponent(matricula)}&processo=${encodeURIComponent(processo)}`;
  const conferir = async () => {
    setBusy(true);
    try {
      const r = await api<Previa>(`${base}/arquivos-tce?previa=1&${qs()}`);
      setPrevia(r);
      if (!matricula) setMatricula(r.matricula);
      if (!processo) setProcesso(r.processo);
    } catch (e) { toast.error((e as Error).message); } finally { setBusy(false); }
  };
  const copiar = () => {
    if (!previa) return;
    navigator.clipboard.writeText(previa.resumo).then(() => toast.success("Resumo copiado.")).catch(() => toast.error("Não foi possível copiar."));
  };
  return (
    <Card className={cn("space-y-2 p-3 text-xs", pronto && "border-success-border")}>
      <div className="flex flex-wrap items-end gap-2">
        <div className="mr-auto">
          <div className="text-sm font-medium">Gerar os arquivos para o FATIMA</div>
          <div className="text-muted-foreground">{pronto ? "Checklist completo. " : ""}Escolha o órgão, confira e baixe o ZIP para importar em Mais › Importar Arquivos.</div>
        </div>
        <FormField label="Órgão (SIGFIS)">
          <Select value={orgao} onChange={(e) => { setOrgao(e.target.value); setPrevia(null); }} className="h-8">
            <option value="">Selecione</option>
            {organs?.results.filter((o) => o.sigfis_code).map((o) => <option key={o.id} value={o.sigfis_code}>{o.sigfis_code} — {o.name}</option>)}
          </Select>
        </FormField>
        <FormField label="Matrícula"><Input className="h-8 w-28" value={matricula} onChange={(e) => setMatricula(e.target.value)} placeholder="do checklist" /></FormField>
        <FormField label="Nº do processo"><Input className="h-8 w-36" value={processo} onChange={(e) => setProcesso(e.target.value)} placeholder="do checklist" /></FormField>
        <Button size="sm" variant="outline" disabled={!orgao || busy} onClick={conferir}>{busy ? <Loader2 className="animate-spin" /> : <FileSearch />} Conferir</Button>
        <Button size="sm" disabled={!orgao || !previa || !Object.keys(previa.contagem).length}
          onClick={() => download(`${base}/arquivos-tce?${qs()}`, "FATIMA.zip").catch((e) => toast.error((e as Error).message))}><Download /> Baixar arquivos (ZIP)</Button>
      </div>
      {previa && (
        <div className="grid gap-2 md:grid-cols-2">
          <div className="space-y-1">
            {Object.entries(FILE_LABEL).map(([f, label]) => (
              <div key={f} className="flex items-center gap-1.5">
                {previa.contagem[f] ? <CheckCircle2 className="h-3.5 w-3.5 text-success" /> : <Circle className="h-3.5 w-3.5 text-muted-foreground" />}
                <span>{f} <span className="text-muted-foreground">({label})</span>: {previa.contagem[f] ? `${previa.contagem[f]} linha(s)` : "não gerado"}</span>
              </div>))}
            {previa.avisos.map((a, i) => <div key={i} className="text-warning">• {a}</div>)}
          </div>
          <div>
            <div className="mb-1 flex items-center justify-between"><span className="font-medium">Passo 1 — digitar no FATIMA (não tem arquivo)</span>
              <Button size="sm" variant="ghost" onClick={copiar}>Copiar</Button></div>
            <pre className="max-h-48 overflow-auto whitespace-pre-wrap rounded border bg-muted/40 p-2 text-2xs thin-scroll">{previa.resumo}</pre>
          </div>
        </div>)}
    </Card>
  );
}


/** Andamento da leitura dos PDFs (cada chamada lê algumas páginas) — depois abre o checklist. */
export function ReadingProgress({ jobId, onDone }: { jobId: string; onDone: () => void }) {
  const base = `leitura/leituras/${jobId}`;
  const [prog, setProg] = useState<Progress | null>(null);
  const started = useRef(false);
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    (async () => {
      for (;;) {
        try {
          const p = await api<Progress>(`${base}/ler`, { method: "POST" });
          setProg(p);
          if (p.situacao !== "LENDO") break;
        } catch (e) { toast.error((e as Error).message); break; }
      }
      onDone();
    })();
  }, [base, onDone]);
  const pct = prog && prog.paginas ? Math.round((prog.paginas_lidas / prog.paginas) * 100) : 0;
  return (
    <Card className="space-y-3 p-5">
      <div className="flex items-center gap-2 text-sm font-medium"><Loader2 className="animate-spin" /> Lendo os documentos do servidor…</div>
      <div className="h-2 overflow-hidden rounded-full bg-muted"><div className="h-full rounded-full bg-primary transition-all" style={{ width: `${pct}%` }} /></div>
      <div className="text-xs text-muted-foreground">{prog ? `${prog.paginas_lidas} de ${prog.paginas} página(s) · ${prog.lidos} de ${prog.total} arquivo(s)` : "Preparando…"} — páginas digitalizadas levam alguns segundos cada; pode deixar esta tela aberta. Ao terminar, o checklist do FATIMA aparece aqui.</div>
    </Card>
  );
}


const LEVEL_STYLE: Record<Nivel, { bar: string; text: string; soft: string; label: string; risco: string }> = {
  BOA: { bar: "bg-success", text: "text-success", soft: "bg-success-soft border-success-border", label: "Boa", risco: "baixo" },
  MEDIA: { bar: "bg-warning", text: "text-warning", soft: "bg-warning-soft border-warning-border", label: "Média", risco: "médio" },
  RUIM: { bar: "bg-critical", text: "text-critical", soft: "bg-critical-soft border-critical-border", label: "Ruim", risco: "alto" },
};

function LevelDot({ nivel }: { nivel: Nivel }) {
  const st = LEVEL_STYLE[nivel];
  return <span className={cn("ml-1 inline-flex items-center gap-1 rounded-full border px-1.5 py-0 text-[10px]", st.soft, st.text)}
    title="Legibilidade da página (confiança da leitura)"><span className={cn("h-1.5 w-1.5 rounded-full", st.bar)} />legibilidade {st.label.toLowerCase()}</span>;
}

/** Medidor de legibilidade dos documentos: quanto pior a imagem, maior o risco de a leitura ter errado um número. */
function QualityMeter({ q, onView }: { q: Qualidade; onView: (v: Ver) => void }) {
  const [open, setOpen] = useState(false);
  if (!q?.nivel) return null;
  const st = LEVEL_STYLE[q.nivel];
  const total = q.paginas || 1;
  const parts: [Nivel, number][] = [["BOA", q.boas ?? 0], ["MEDIA", q.medias ?? 0], ["RUIM", q.ruins ?? 0]];
  return (
    <Card className={cn("space-y-2 border p-3 text-xs", st.soft)}>
      <div className="flex flex-wrap items-center gap-3">
        <div className="flex items-center gap-2">
          <div className="flex gap-0.5" aria-hidden>
            {(["BOA", "MEDIA", "RUIM"] as Nivel[]).map((n) => (
              <span key={n} className={cn("h-5 w-3 rounded-sm", n === q.nivel ? LEVEL_STYLE[n].bar : "bg-muted")} />))}
          </div>
          <div>
            <div className={cn("text-sm font-semibold", st.text)}>Legibilidade dos documentos: {st.label}</div>
            <div className="text-muted-foreground">Risco de leitura errada: <b className={st.text}>{st.risco}</b>{q.nivel !== "BOA" ? " — confira os valores na página antes de usar (clique no resultado para ver)." : "."}</div>
          </div>
        </div>
        <div className="ml-auto flex min-w-[220px] flex-1 flex-col gap-1 sm:max-w-xs">
          <div className="flex h-2 overflow-hidden rounded-full bg-muted">
            {parts.map(([n, v]) => v > 0 && <div key={n} className={LEVEL_STYLE[n].bar} style={{ width: `${(v / total) * 100}%` }} />)}
          </div>
          <div className="flex justify-between text-2xs text-muted-foreground tabular-nums">
            <span>{q.boas} boa(s)</span><span>{q.medias} média(s)</span><span>{q.ruins} ruim(ns)</span>
          </div>
        </div>
        <Button size="sm" variant="ghost" onClick={() => setOpen((v) => !v)}>{open ? "Ocultar" : "Ver por documento"}</Button>
      </div>
      {open && (
        <div className="divide-y rounded border bg-card">
          {q.arquivos.map((a) => (
            <div key={a.arquivo} className="flex flex-wrap items-center gap-2 px-2 py-1.5">
              <span className={cn("h-2 w-2 shrink-0 rounded-full", LEVEL_STYLE[a.nivel].bar)} />
              <span className="min-w-0 flex-1 truncate">{a.nome}</span>
              <span className={cn("font-medium", LEVEL_STYLE[a.nivel].text)}>{a.nivel_display}</span>
              <span className="text-muted-foreground tabular-nums">confiança {a.confianca}% · {a.paginas} pág.</span>
              {a.paginas_ruins.length > 0 && (
                <span className="flex flex-wrap items-center gap-1 text-critical">ruins:
                  {a.paginas_ruins.slice(0, 12).map((n) => <button key={n} type="button" className="underline" onClick={() => onView({ arquivo: a.arquivo, pagina: n, titulo: a.nome })}>{n}</button>)}
                  {a.paginas_ruins.length > 12 ? "…" : ""}</span>)}
            </div>))}
          <p className="px-2 py-1.5 text-2xs text-muted-foreground">Medido pela confiança da leitura em cada palavra: boa ≥ 82%, média 65–81%, ruim abaixo de 65% ou página quase sem texto legível. PDF com texto digital é sempre boa.</p>
        </div>)}
    </Card>
  );
}


/** Concluir (fecha a remessa; os dados já estão gravados) ou reabrir (com motivo). */
export function CloseDialog({ base, mode, faltam, onClose, onDone }: { base: string; mode: "concluir" | "reabrir"; faltam: number;
  onClose: () => void; onDone: (m: "concluir" | "reabrir") => void }) {
  const [motivo, setMotivo] = useState("");
  const [busy, setBusy] = useState(false);
  const go = async () => {
    setBusy(true);
    try {
      await api(`${base}/${mode === "concluir" ? "concluir-remessa" : "reabrir-remessa"}`, { method: "POST", body: { motivo } });
      toast.success(mode === "concluir" ? "Remessa concluída." : "Remessa reaberta.");
      onDone(mode);
    } catch (e) { toast.error((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <Dialog open onOpenChange={(v) => !v && onClose()}>
      <DialogContent size="sm">
        <DialogHeader><DialogTitle>{mode === "concluir" ? "Concluir a remessa" : "Reabrir a remessa"}</DialogTitle></DialogHeader>
        <DialogBody className="space-y-3 text-sm">
          {mode === "concluir" ? (
            <>
              <p>Tudo o que foi escolhido já está gravado. Ao concluir, a remessa sai da lista de pendentes, fica só para consulta e os arquivos continuam disponíveis para baixar.</p>
              {faltam > 0 && <p className="rounded border border-warning-border bg-warning-soft p-2 text-xs text-warning">Ainda falta(m) {faltam} dado(s) obrigatório(s) do checklist. Pode concluir assim mesmo e reabrir depois.</p>}
            </>
          ) : (
            <FormField label="Por que vai reabrir?" required><Input value={motivo} onChange={(e) => setMotivo(e.target.value)} placeholder="Ex.: faltou a portaria" /></FormField>
          )}
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={onClose}>Cancelar</Button>
            <Button disabled={busy || (mode === "reabrir" && motivo.trim().length < 5)} onClick={go}>{busy && <Loader2 className="animate-spin" />} {mode === "concluir" ? "Concluir" : "Reabrir"}</Button>
          </div>
        </DialogBody>
      </DialogContent>
    </Dialog>
  );
}


type Planilha = { fundamentacao: string; metodo: string; forma: string; data_base: string; reforma: string | null; antes_da_reforma: boolean;
  competencias: number; competencias_media: number; tabela_fatores: string; media80: string | null; media100: string | null; media_usada: string | null;
  tempo_dias: number; tempo_anos: number; periodos: { inicio: string; fim: string; dias: number; natureza: string; origem: string }[];
  remuneracao: string | null; percentual: string | null; fracao: string | null; fator_fatima?: string | null; valor: string | null; avisos: string[];
  salarios: { competencia: string; valor: string; fator: string; atualizado: string; usado: boolean }[] };
const NATUREZA: Record<string, string> = { "01": "INSS iniciativa privada", "02": "INSS outros órgãos públicos", "03": "RPPS outros órgãos públicos",
  "04": "Forças Armadas", "05": "RPPS órgão de origem", INSS_ORIGEM: "INSS órgão de origem" };

/** Planilha de proventos pela legislação: média (80% maiores antes da reforma, 100% depois) e a forma de cálculo da
 * fundamentação escolhida. "Usar na remessa" leva média, valor e parcela única (portaria fechada). */
export function PlanilhaCard({ base, fundamentacoes, escolhida, onApplied }: { base: string; fundamentacoes: string[]; escolhida: string; onApplied: () => void }) {
  const [fund, setFund] = useState(escolhida);
  const [r, setR] = useState<Planilha | null>(null);
  const [busy, setBusy] = useState(false);
  const [ver, setVer] = useState(false);
  useEffect(() => { if (escolhida && !fund) setFund(escolhida); }, [escolhida]); // eslint-disable-line react-hooks/exhaustive-deps
  const calc = async () => {
    setBusy(true);
    try { setR(await api<Planilha>(`${base}/planilha-proventos?fundamentacao=${encodeURIComponent(fund)}`)); }
    catch (e) { toast.error((e as Error).message); setR(null); } finally { setBusy(false); }
  };
  const aplicar = async () => {
    try {
      await api(`${base}/planilha-proventos/aplicar`, { method: "POST", body: { fundamentacao: fund } });
      toast.success("Média, proventos e parcela única levados para a remessa.");
      onApplied();
    } catch (e) { toast.error((e as Error).message); }
  };
  const br = (v: string | null) => (v ? formatCurrency(v) : "—");
  return (
    <Card className="space-y-2 p-3 text-xs">
      <div className="flex flex-wrap items-end gap-2">
        <div className="mr-auto">
          <div className="text-sm font-medium">Planilha de proventos (conforme a legislação)</div>
          <div className="text-muted-foreground">Antes da reforma: média dos 80% maiores salários. Depois: 100% da média, 60% + 2% por ano acima de 20. Integralidade: última remuneração.</div>
        </div>
        <FormField label="Fundamentação constitucional" className="min-w-0 flex-1 sm:max-w-xl">
          <Select value={fund} onChange={(e) => { setFund(e.target.value); setR(null); }} className="h-8">
            <option value="">Selecione</option>{fundamentacoes.map((f) => <option key={f} value={f}>{f}</option>)}
          </Select>
        </FormField>
        <Button size="sm" variant="outline" disabled={!fund || busy} onClick={calc}>{busy ? <Loader2 className="animate-spin" /> : <FileSearch />} Calcular</Button>
      </div>
      {r && (
        <div className="space-y-2">
          <div className="grid gap-2 sm:grid-cols-4">
            {[["Valor dos proventos", br(r.valor)], ["Média usada", r.media_usada ? `${br(r.media_usada)} (${r.antes_da_reforma ? "80% maiores" : "100%"})` : "não usa média"],
              ["Tempo de contribuição", `${r.tempo_anos} anos (${r.tempo_dias} dias)`], ["Salários na média", `${r.competencias_media} de ${r.competencias}`]].map(([k, v]) => (
              <div key={k} className="rounded bg-muted/50 p-2"><div className="text-2xs text-muted-foreground">{k}</div><div className="font-semibold tabular-nums">{v}</div></div>))}
          </div>
          <p><b>Forma:</b> {r.forma}{r.percentual ? ` — ${r.percentual}%` : ""}{r.fracao ? ` — proporcionalidade ${r.fracao}` : ""}{r.fator_fatima ? ` — fator de proporcionalidade no FATIMA: ${r.fator_fatima.replace(".", ",")}` : ""}. Data-base {new Date(`${r.data_base}T12:00`).toLocaleDateString("pt-BR")}{r.reforma ? ` · reforma local ${new Date(`${r.reforma}T12:00`).toLocaleDateString("pt-BR")}` : ""}{r.tabela_fatores ? ` · fatores ${r.tabela_fatores}` : " · sem tabela de fatores (valores nominais)"}.</p>
          {r.avisos.map((a, i) => <div key={i} className="rounded bg-warning-soft px-2 py-1 text-warning">{a}</div>)}
          {r.periodos.length > 0 && (
            <div className="overflow-x-auto"><table className="w-full text-2xs tabular-nums"><thead><tr className="text-muted-foreground"><th className="text-left">Período</th><th className="text-right">Dias</th><th className="text-left">Natureza</th><th className="text-left">Origem</th></tr></thead>
              <tbody>{r.periodos.map((p, i) => <tr key={i} className="border-t"><td>{p.inicio} a {p.fim}</td><td className="text-right">{p.dias}</td><td>{NATUREZA[p.natureza] ?? p.natureza}</td><td>{p.origem}</td></tr>)}</tbody></table></div>)}
          <div className="flex flex-wrap gap-2">
            <Button size="sm" onClick={aplicar} disabled={!r.valor}><CheckCircle2 /> Usar na remessa</Button>
            <Button size="sm" variant="outline" onClick={() => download(`${base}/planilha-proventos?formato=pdf&fundamentacao=${encodeURIComponent(fund)}`, "Planilha_de_proventos.pdf").catch((e) => toast.error((e as Error).message))}><Download /> Planilha em PDF</Button>
            <Button size="sm" variant="ghost" onClick={() => setVer((v) => !v)}>{ver ? "Ocultar salários" : "Ver salários da média"}</Button>
          </div>
          {ver && (
            <div className="max-h-64 overflow-auto rounded border thin-scroll"><table className="w-full text-2xs tabular-nums">
              <thead className="sticky top-0 bg-card"><tr className="text-muted-foreground"><th className="text-left">Competência</th><th className="text-right">Valor</th><th className="text-right">Fator</th><th className="text-right">Atualizado</th><th>Na média</th></tr></thead>
              <tbody>{r.salarios.map((x) => <tr key={x.competencia} className={cn("border-t", !x.usado && "text-muted-foreground line-through decoration-1")}>
                <td>{x.competencia}</td><td className="text-right">{br(x.valor)}</td><td className="text-right">{x.fator || "—"}</td><td className="text-right">{br(x.atualizado)}</td><td className="text-center">{x.usado ? "✓" : ""}</td></tr>)}</tbody>
            </table></div>)}
        </div>)}
    </Card>
  );
}
