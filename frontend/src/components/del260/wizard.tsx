"use client";

/**
 * Deliberação TCE-RJ 260 — conferência do processo de aposentadoria PASSO A PASSO (como no FATIMA), com o processo
 * lido ao lado: documentos à esquerda, passo no centro, página do documento à direita. Cada passo mostra as críticas
 * do manual (ERRO impede a remessa ao TCE; ALERTA não impede) — calculadas no backend (`del260_review`).
 */
import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import useSWR from "swr";
import { toast } from "sonner";
import {
  AlertTriangle, ArrowLeft, ArrowRight, Check, CheckCircle2, Download, Eye, FileSearch, FileText, Keyboard, Loader2, Pencil, Plus, Save, ShieldCheck,
  Trash2, Upload, XCircle,
} from "lucide-react";

import { CompleteForm, LastPay, SalaryImport, type Info } from "@/components/concessao/del260-card";
import { JobView, NewJob } from "@/components/leitura/pages";
import { RppsReadyBanner } from "@/components/del260/rpps-config";
import { ReadingProgress, RemessaTce, SalaryOnlyUpload } from "@/components/leitura/remessa";
import { useSession } from "@/components/providers/session-provider";
import { FormField } from "@/components/shared/form-field";
import { PageHeader } from "@/components/shared/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Dialog, DialogBody, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input, Select } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { api, ApiError, download, fetcher } from "@/lib/api";
import { cn } from "@/lib/utils";

type Critica = { nivel: "erro" | "alerta"; campo: string; mensagem: string; manual: string; passo?: number };
type Passo = { numero: number; titulo: string; status: "ok" | "alerta" | "erro"; criticas: Critica[] };
type Periodo = { inicio: string; fim: string; natureza: string; descricao: string; dias_brutos: number; deducoes: number; dias: number; origem: boolean; magisterio: boolean };
type DocProc = { tipo: string; titulo: string; pagina_inicial: number; pagina_final: number; uso: string };
type Arquivo = { leitura: string; arquivo: string; nome: string; paginas: number; documentos: DocProc[] };
type Parcela = { nome: string; valor: string; fundamentacao: string; correlacao: string; percentual?: string; fator?: string };
type Dados = Record<string, string | number | boolean | null | Parcela[] | Record<string, string>[]> & {
  proventos: Parcela[]; remuneracao: Parcela[]; acumulacoes: Record<string, string>[];
};
type Review = {
  passos: Passo[]; erros: number; alertas: number; modalidade: string; modalidade_nome: string; media_pela_media: boolean;
  periodos: Periodo[]; averbacoes: number; salarios: number; editavel: boolean; dados: Dados; leitura: string;
  acumulacao_lida: { acumula?: boolean; pagina?: number | null; trecho?: string; outras_matriculas?: string[] };
  documentos: { codigo: string; titulo: string; situacao: "ok" | "faltando" | "opcional"; tipo: string; uso: string }[]; arquivos_processo: Arquivo[];
  analise: Analise;
};
type Analise = {
  regra: { codigo: string; nome: string; fundamento: string } | null; origem_regra: string; data_apuracao: string | null;
  linhas: { chave: string; requisito: string; exigido: string; remessa: string; situacao: "Atendido" | "Não atendido" | "N/A" }[];
  atendida: boolean | null; avisos: string[]; nota: string; regras: { codigo: string; nome: string; fundamento: string }[];
};
type Concession = { id: string; process_code: string; kind_display: string; person_name: string; person: string; stage_display: string };

const MODALIDADES: Record<string, string> = {
  "01": "Voluntária integral", "02": "Voluntária especial", "03": "Voluntária proporcional por idade", "04": "Compulsória integral",
  "05": "Compulsória proporcional", "06": "Invalidez integral", "07": "Invalidez proporcional",
  "08": "Voluntária proporcional por tempo de contribuição", "09": "Voluntária com redutor",
};
const VALIDADE = [[1, "Data da publicação"], [2, "Data do laudo médico"], [3, "Data do requerimento"], [4, "Data do afastamento"],
  [5, "Data limite de permanência (compulsória)"], [6, "Outra"]] as const;
const ADMISSAO = [[1, "Contrato temporário"], [2, "Contrato por prazo indeterminado"], [3, "Concurso público"], [4, "Nomeação direta"]] as const;
const NATUREZA = [["PORTARIA", "Portaria"], ["DECRETO", "Decreto"], ["RESOLUCAO", "Resolução"], ["OUTROS", "Outros"]] as const;
const CAUSAS = [[1, "Acidente em serviço"], [2, "Moléstia profissional"], [3, "Doença grave, contagiosa ou incurável"], [4, "Outras"]] as const;
const CORRELACAO = ["Vencimento", "ATS", "Gratificação", "Adicional", "Função", "Vantagem pessoal", "Média", "Complemento", "Outros"];
// documento do processo que cada passo abre ao lado
const STEP_DOC: Record<number, string[]> = {
  0: [], 1: ["REQUERIMENTO", "ATO", "RG_CPF"], 2: ["CTC", "HISTORICO_FUNCIONAL"], 3: ["CONTRACHEQUE"], 4: ["HISTORICO_CONTRIBUICOES", "FICHA_FINANCEIRA"],
  5: ["MEMORIA_CALCULO", "ATO"], 6: ["ATO", "PUBLICACAO"], 7: ["DECLARACAO_ACUMULACAO"], 8: ["DECLARACAO_REGENCIA"], 9: [], 10: [],
};
const brl = (v: string | number) => Number(v || 0).toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const br = (iso: string) => (iso ? iso.slice(0, 10).split("-").reverse().join("/") : "—");

export function Del260Wizard({ id }: { id: string }) {
  const { can } = useSession();
  const canEdit = can("concessao.tce", "editar");
  const conc = useSWR<Concession>(`concessoes/${id}`, fetcher);
  const rev = useSWR<Review>(`concessoes/${id}/deliberacao260/revisao`, fetcher);
  const info = useSWR<Info>(`concessoes/${id}/deliberacao260`, fetcher);
  const [step, setStep] = useState(1);
  const [form, setForm] = useState<Record<string, unknown>>({});
  const [busy, setBusy] = useState(false);
  const [viewer, setViewer] = useState<{ leitura: string; arquivo: string; page: number; titulo: string } | null>(null);
  const [marking, setMarking] = useState("");
  const r = rev.data;

  useEffect(() => { setForm({}); }, [step]);
  // ao trocar de passo, abre ao lado a página do documento correspondente (se a leitura o encontrou)
  useEffect(() => {
    if (!r) return;
    for (const t of STEP_DOC[step] ?? []) {
      for (const f of r.arquivos_processo) {
        const d = f.documentos.find((x) => x.tipo === t && (step !== 3 || x.uso === "atividade"));
        if (d) { setViewer({ leitura: f.leitura, arquivo: f.arquivo, page: d.pagina_inicial, titulo: d.titulo }); return; }
      }
    }
  }, [step, r]);

  const refresh = () => { rev.mutate(); info.mutate(); };
  const val = (k: string) => (k in form ? form[k] : r?.dados[k]) as string | number | boolean | null | undefined;
  const set = (k: string, v: unknown) => setForm((f) => ({ ...f, [k]: v }));
  const dirty = Object.keys(form).length > 0;
  const save = async (extra: Record<string, unknown> = {}) => {
    const body = { ...form, ...extra };
    if (!Object.keys(body).length) { toast.info("Nada a salvar neste passo."); return; }
    setBusy(true);
    try {
      const res = await api<Review>(`concessoes/${id}/deliberacao260/passo`, { method: "POST", body });
      rev.mutate(res, { revalidate: false });
      info.mutate();
      setForm({});
      toast.success("Salvo.");
    } catch (err) { toast.error((err as Error).message); } finally { setBusy(false); }
  };
  const prefill = async () => {
    setBusy(true);
    try {
      const res = await api<Review & { preenchido: string[] }>(`concessoes/${id}/deliberacao260/preencher`, { method: "POST", body: {} });
      rev.mutate(res, { revalidate: false });
      info.mutate();
      if (res.preenchido.length) toast.success(`Preenchido com a leitura: ${res.preenchido.join(" · ")}`, { duration: 9000 });
      else toast.info("Nada a completar: o que a leitura trouxe já está preenchido (o restante precisa ser informado).");
    } catch (err) { toast.error((err as Error).message); } finally { setBusy(false); }
  };
  const zip = async () => {
    if (r && r.erros > 0 && !window.confirm(`Há ${r.erros} erro(s) que o TCE-RJ não aceita. Gerar os arquivos mesmo assim (para conferência)?`)) return;
    download(`concessoes/${id}/deliberacao260/zip`, "Deliberacao260.zip").catch((e) => toast.error((e as Error).message));
  };

  if (!r || !conc.data) return <Card><CardContent className="p-6"><Loader2 className="animate-spin" /></CardContent></Card>;
  const passo = r.passos[step - 1];
  const okSteps = r.passos.slice(0, 10).filter((p) => p.status !== "erro").length;
  const lock = !r.editavel; // concessão feita no SIST: dados do ato fixados na assinatura

  return (
    <div className="space-y-3">
      <PageHeader title={`Deliberação 260 — ${conc.data.person_name}`}
        description={`Processo ${r.dados.processo} · ${conc.data.kind_display} · ${conc.data.stage_display}`}
        breadcrumb={[{ label: "Deliberação 260 (TCE-RJ)" }, { label: "Processos concedidos", href: "/deliberacao260" }, { label: String(r.dados.processo) }]}
        actions={
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" size="sm" asChild><Link href={`/concessao/processo/${id}`}><ArrowLeft /> Concessão</Link></Button>
            {canEdit && r.leitura && <Button variant="outline" size="sm" disabled={busy} onClick={prefill}
              title="Completa o que estiver vazio com os dados do processo lido (nada é sobrescrito)"><FileText /> Preencher com a leitura</Button>}
            {canEdit && <Button variant="outline" size="sm" disabled={!dirty || busy} onClick={() => save()}><Save /> Salvar rascunho</Button>}
            <Button variant="outline" size="sm" onClick={() => { refresh(); setStep(11); }}><ShieldCheck /> Validar pendências</Button>
            <Button size="sm" onClick={zip}><Download /> Gerar arquivos (ZIP)</Button>
          </div>} />

      {/* passos */}
      <Card>
        <CardContent className="overflow-x-auto p-3">
          <ol className="flex min-w-[860px] items-start">
            {r.leitura && <StepZero active={step === 0} done onClick={() => setStep(0)} />}
            {r.passos.map((p) => (
              <li key={p.numero} className="flex flex-1 flex-col items-center">
                <button type="button" onClick={() => setStep(p.numero)} className="group flex flex-col items-center gap-1 text-center">
                  <span className={cn("relative flex h-9 w-9 items-center justify-center rounded-full border-2 text-sm font-semibold",
                    step === p.numero ? "border-primary bg-primary text-primary-foreground" : "bg-card",
                    step !== p.numero && p.status === "ok" && "border-success text-success",
                    step !== p.numero && p.status === "alerta" && "border-warning text-warning",
                    step !== p.numero && p.status === "erro" && "border-critical text-critical")}>
                    {p.numero}
                    {p.numero < 11 && p.status !== "ok" && <span className={cn("absolute -right-1 -top-1 h-3 w-3 rounded-full border-2 border-card", p.status === "erro" ? "bg-critical" : "bg-warning")} />}
                  </span>
                  <span className={cn("max-w-[96px] text-[11px] leading-tight", step === p.numero ? "font-semibold text-primary" : "text-muted-foreground group-hover:text-foreground")}>{p.titulo}</span>
                </button>
              </li>
            ))}
          </ol>
        </CardContent>
      </Card>

      {step === 0 && r.leitura && (
        <>
          <p className="text-xs text-muted-foreground">Passo 0 — a leitura do PDF do processo: confira os dados lidos ao lado das páginas. Depois de aplicada e
            implantada, siga para o <button type="button" className="text-primary underline" onClick={() => setStep(1)}>Passo 1</button>.</p>
          <JobView id={r.leitura} onChanged={refresh} />
        </>
      )}
      {step > 0 && <div className={cn("grid gap-3", viewer ? "xl:grid-cols-[250px_minmax(0,1fr)_minmax(0,0.9fr)]" : "xl:grid-cols-[250px_minmax(0,1fr)]")}>
        {/* coluna esquerda: documentos do processo e situação */}
        <div className="space-y-3">
          <Card>
            <CardContent className="space-y-2 p-3 text-xs">
              <div className="font-semibold">Documentos do processo</div>
              {r.arquivos_processo.length === 0 && <p className="text-muted-foreground">Nenhum processo lido para esta pessoa. Use o <Link className="text-primary underline" href="/concessao/leitura">Leitor inteligente</Link>.</p>}
              {r.arquivos_processo.map((f) => (
                <div key={f.arquivo} className="space-y-0.5">
                  <div className="flex items-center gap-1 font-medium"><FileText className="h-3.5 w-3.5 text-critical" /><span className="truncate" title={f.nome}>{f.nome}</span></div>
                  <div className="text-2xs text-muted-foreground">{f.paginas} página(s)</div>
                  <ul className="max-h-72 overflow-y-auto pl-1">
                    {f.documentos.map((d, i) => (
                      <li key={i}>
                        <button type="button" onClick={() => setViewer({ leitura: f.leitura, arquivo: f.arquivo, page: d.pagina_inicial, titulo: d.titulo })}
                          className={cn("flex w-full items-center justify-between gap-1 rounded px-1 py-0.5 text-left hover:bg-muted",
                            viewer?.arquivo === f.arquivo && viewer.page === d.pagina_inicial && "bg-muted font-medium")}>
                          <span className="truncate">{d.titulo}{d.uso === "atividade" ? " (atividade)" : ""}</span>
                          <span className="shrink-0 text-2xs text-muted-foreground">p.{d.pagina_inicial}{d.pagina_final > d.pagina_inicial ? `–${d.pagina_final}` : ""}</span>
                        </button>
                      </li>))}
                  </ul>
                </div>))}
            </CardContent>
          </Card>
          <Card>
            <CardContent className="space-y-2 p-3 text-xs">
              <div className="flex items-center justify-between font-semibold"><span>Situação</span><span>{Math.round((100 * okSteps) / 10)}%</span></div>
              <div className="h-2 overflow-hidden rounded-full bg-muted"><div className="h-full bg-success" style={{ width: `${(100 * okSteps) / 10}%` }} /></div>
              <ul className="space-y-1">
                {r.passos.slice(0, 10).map((p) => (
                  <li key={p.numero}><button type="button" className="flex w-full items-center gap-1.5 text-left hover:underline" onClick={() => setStep(p.numero)}>
                    <StatusIcon s={p.status} /> {p.titulo}
                    {p.criticas.length > 0 && <span className="ml-auto text-2xs text-muted-foreground">{p.criticas.length}</span>}
                  </button></li>))}
              </ul>
              <div className="flex gap-1.5 pt-1"><Badge variant={r.erros ? "critical" : "success"}>{r.erros} erro(s)</Badge><Badge variant={r.alertas ? "warning" : "neutral"}>{r.alertas} alerta(s)</Badge></div>
            </CardContent>
          </Card>
        </div>

        {/* centro: o passo */}
        <Card className="min-w-0">
          <CardContent className="space-y-4 p-4 text-xs">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h2 className="text-lg font-bold">Passo {step} — {passo.titulo}</h2>
              {lock && step !== 10 && <span className="text-2xs text-muted-foreground">Concessão feita no SIST: os dados do ato foram fixados na assinatura (só leitura aqui).</span>}
            </div>
            {step < 10 && <Criticas list={passo.criticas} />}

            {step === 1 && (
              <>
                <Section title="Dados do servidor">
                  <Grid>
                    <Show label="Nome" v={r.dados.nome} /><Show label="CPF" v={r.dados.cpf} /><Show label="Sexo" v={r.dados.sexo} />
                    <Show label="Data de nascimento" v={br(String(r.dados.nascimento || ""))} /><Show label="Órgão" v={r.dados.orgao} />
                    <Show label="Matrícula" v={r.dados.matricula} /><Show label="Cargo inicial" v={r.dados.cargo} />
                    <F label="Carreira / classe / nível" campo="Carreira"><Input value={String(val("carreira") ?? "")} maxLength={50} disabled={!canEdit} onChange={(e) => set("carreira", e.target.value)} /></F>
                    <F label="Data de ingresso no cargo" campo="Data de ingresso"><Input type="date" value={String(val("ingresso") ?? "")} disabled={!canEdit} onChange={(e) => set("ingresso", e.target.value)} /></F>
                    <F label="Forma de admissão"><Select value={String(val("forma_admissao") ?? "")} disabled={!canEdit} onChange={(e) => set("forma_admissao", e.target.value)}>
                      <option value="">Selecione…</option>{ADMISSAO.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></F>
                  </Grid>
                  {info.data && info.data.faltando.length > 0 && canEdit && (
                    <div className="mt-2 rounded border border-critical/40 bg-critical-soft/30 p-2"><b>Falta para identificar no SIGFIS:</b>
                      <ul className="ml-4 list-disc">{info.data.faltando.map((m) => <li key={m}>{m}</li>)}</ul>
                      <CompleteForm id={id} info={info.data} onDone={refresh} /></div>)}
                  <label className="mt-2 flex items-center gap-2"><input type="checkbox" checked={Boolean(val("cargo_alterado"))} disabled={!canEdit} onChange={(e) => set("cargo_alterado", e.target.checked)} />
                    O cargo inicial foi alterado por mudança de nomenclatura, transformação ou reenquadramento?</label>
                  {Boolean(val("cargo_alterado")) && (
                    <Grid>
                      <F label="Último cargo"><Input maxLength={50} value={String(val("ultimo_cargo") ?? "")} disabled={!canEdit} onChange={(e) => set("ultimo_cargo", e.target.value)} /></F>
                      <F label="Ingresso no último cargo"><Input type="date" value={String(val("ultimo_cargo_ingresso") ?? "")} disabled={!canEdit} onChange={(e) => set("ultimo_cargo_ingresso", e.target.value)} /></F>
                      <F label="Fundamento do enquadramento" wide><Input value={String(val("enquadramento_fundamento") ?? "")} disabled={!canEdit} onChange={(e) => set("enquadramento_fundamento", e.target.value)} /></F>
                      <label className="flex items-center gap-2"><input type="checkbox" checked={val("mesma_escolaridade") !== false} disabled={!canEdit} onChange={(e) => set("mesma_escolaridade", e.target.checked)} /> Mesmo nível de escolaridade do cargo inicial</label>
                    </Grid>)}
                </Section>
                <Section title="Dados da aposentadoria">
                  <Grid>
                    <F label="Modalidade no TCE-RJ" campo="Modalidade" hint={`Sugerida: ${r.modalidade} — ${MODALIDADES[r.modalidade] ?? "?"}`}>
                      <Select value={String(val("modalidade_tce") ?? "")} disabled={!canEdit} onChange={(e) => set("modalidade_tce", e.target.value)}>
                        <option value="">Usar a sugerida</option>{Object.entries(MODALIDADES).map(([k, l]) => <option key={k} value={k}>{k} — {l}</option>)}</Select></F>
                    <F label="Nº do processo de origem"><Input value={String(r.dados.processo)} disabled /></F>
                    <F label="Data do requerimento"><Input type="date" value={String(val("requerimento") ?? "")} disabled={!canEdit || lock} onChange={(e) => set("requerimento", e.target.value)} /></F>
                    <F label="Fundamentação constitucional da concessão" campo="Fundamentação constitucional" wide><Input value={String(val("fundamentacao") ?? "")} disabled={!canEdit || lock} onChange={(e) => set("fundamentacao", e.target.value)} /></F>
                    <F label="Legislação local que fundamenta a concessão" campo="Legislação local" wide hint="Artigo da lei do ente que complementa a regra constitucional (ex.: “art. 62 da Lei nº 3.965/2011”)."><Input value={String(val("legislacao_local") ?? "")} disabled={!canEdit || lock} onChange={(e) => set("legislacao_local", e.target.value)} /></F>
                    <F label="Data de validade"><Input type="date" value={String(val("validade") ?? "")} disabled={!canEdit || lock} onChange={(e) => set("validade", e.target.value)} /></F>
                    <F label="Classificação da data de validade"><Select value={String(val("validade_classe") ?? "")} disabled={!canEdit || lock} onChange={(e) => set("validade_classe", e.target.value)}>
                      <option value="">Selecione…</option>{VALIDADE.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></F>
                    {String(val("validade_classe")) === "6" && <F label="Descreva a data de validade"><Input value={String(val("validade_outros") ?? "")} disabled={!canEdit} onChange={(e) => set("validade_outros", e.target.value)} /></F>}
                    <F label="Fundamentação legal da data de validade" campo="Fundamentação da data de validade" wide
                      hint="Lei do ente que diz que a aposentadoria vale a partir da data classificada acima. Ex.: “Art. 58 da Lei Municipal nº 3.965/2011 — proventos devidos a partir da publicação do ato”."><Input value={String(val("validade_fundamento") ?? "")} disabled={!canEdit || lock} onChange={(e) => set("validade_fundamento", e.target.value)} /></F>
                    <label className="flex items-center gap-2"><input type="checkbox" checked={Boolean(val("integralidade"))} disabled={!canEdit || lock} onChange={(e) => set("integralidade", e.target.checked)} /> Integralidade</label>
                    <label className="flex items-center gap-2"><input type="checkbox" checked={Boolean(val("paridade"))} disabled={!canEdit || lock} onChange={(e) => set("paridade", e.target.checked)} /> Paridade</label>
                    <label className="flex items-center gap-2"><input type="checkbox" checked={Boolean(val("judicial"))} disabled={!canEdit || lock} onChange={(e) => set("judicial", e.target.checked)} /> Decorre de decisão judicial</label>
                    {Boolean(val("judicial")) && <F label="Nº do processo judicial" campo="Decisão judicial"><Input value={String(val("processo_judicial") ?? "")} disabled={!canEdit || lock} onChange={(e) => set("processo_judicial", e.target.value)} /></F>}
                  </Grid>
                  {["06", "07"].includes(String(val("modalidade_tce") || r.modalidade)) && (
                    <Grid>
                      <F label="Causa da invalidez" campo="Causa da invalidez"><Select value={String(val("causa_invalidez") ?? "")} disabled={!canEdit || lock} onChange={(e) => set("causa_invalidez", e.target.value)}>
                        <option value="">Selecione…</option>{CAUSAS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></F>
                      <F label="CID"><Input maxLength={10} value={String(val("cid") ?? "")} disabled={!canEdit || lock} onChange={(e) => set("cid", e.target.value)} /></F>
                      <F label="Data do laudo médico" campo="Laudo médico"><Input type="date" value={String(val("laudo") ?? "")} disabled={!canEdit || lock} onChange={(e) => set("laudo", e.target.value)} /></F>
                    </Grid>)}
                </Section>
              </>
            )}

            {step === 2 && (
              <>
                <Section title={`Tempo de serviço / contribuição (${r.periodos.length})`}>
                  <Table>
                    <TableHeader><TableRow><TableHead>Órgão / período</TableHead><TableHead>Natureza</TableHead><TableHead>Início</TableHead><TableHead>Fim</TableHead><TableHead className="text-right">Bruto</TableHead><TableHead className="text-right">Deduções</TableHead><TableHead className="text-right">Líquido</TableHead></TableRow></TableHeader>
                    <TableBody>
                      {r.periodos.map((p, i) => (
                        <TableRow key={i}><TableCell>{p.descricao || "—"}{p.origem && <Badge variant="info" className="ml-1">RPPS órgão de origem</Badge>}</TableCell>
                          <TableCell>{p.natureza}</TableCell><TableCell>{br(p.inicio)}</TableCell><TableCell>{br(p.fim)}</TableCell>
                          <TableCell className="text-right tabular">{p.dias_brutos}</TableCell><TableCell className="text-right tabular">{p.deducoes}</TableCell><TableCell className="text-right tabular">{p.dias}</TableCell></TableRow>))}
                      <TableRow><TableCell colSpan={6} className="font-semibold">Tempo total</TableCell><TableCell className="text-right font-semibold tabular">{r.periodos.reduce((s, p) => s + p.dias, 0)} dias</TableCell></TableRow>
                    </TableBody>
                  </Table>
                  <p className="text-muted-foreground">Os períodos vêm do vínculo e das averbações ({r.averbacoes}). Para incluir ou corrigir: <Link className="text-primary underline" href={`/cadastros/pessoas/${conc.data.person}`}>Pasta do Servidor</Link> › Benefícios (tempo e averbações) e Vida Funcional (afastamentos).</p>
                </Section>
                {info.data && <FictoEditor id={id} info={info.data} canEdit={canEdit} onDone={refresh} />}
              </>
            )}

            {step === 3 && info.data && (
              <>
                <F label="Mês e ano da última remuneração (antes da inativação)" campo="Mês e ano"><Input type="month" className="w-48" value={String(val("ultima_remuneracao_competencia") ?? "")} disabled={!canEdit} onChange={(e) => set("ultima_remuneracao_competencia", e.target.value)} /></F>
                <LastPay id={id} info={info.data} canEdit={canEdit} onDone={refresh} />
                {r.dados.remuneracao.length > 0 && <ParcelTable rows={r.dados.remuneracao} />}
              </>
            )}

            {step === 4 && info.data && (
              r.media_pela_media ? (
                <>
                  <F label="Média dos salários de contribuição (R$)" campo="Média" hint="Apurada na forma da lei (Lei 10.887/2004 ou lei do ente). Obrigatória.">
                    <Input className="w-48" inputMode="decimal" value={String(val("media") ?? "")} disabled={!canEdit} onChange={(e) => set("media", e.target.value)} /></F>
                  <SalaryImport info={info.data} canEdit={canEdit} onDone={refresh} />
                </>
              ) : <p className="rounded border bg-muted/30 p-3">Proventos com integralidade e paridade: o Passo 4 (salários de contribuição) não se aplica.</p>
            )}

            {step === 5 && <ProventosEditor r={r} canEdit={canEdit && !lock} onSave={(rows) => save({ proventos: rows })} busy={busy} />}

            {step === 6 && (
              <Section title="Ato concessório e publicação">
                <Grid>
                  <F label="Natureza do ato"><Select value={String(val("ato_natureza") ?? "")} disabled={!canEdit || lock} onChange={(e) => set("ato_natureza", e.target.value)}>
                    <option value="">Selecione…</option>{NATUREZA.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></F>
                  <F label="Nº do ato"><Input value={String(val("ato_numero") ?? "")} disabled={!canEdit || lock} onChange={(e) => set("ato_numero", e.target.value)} /></F>
                  <F label="Data de emissão"><Input type="date" value={String(val("ato_data") ?? "")} disabled={!canEdit || lock} onChange={(e) => set("ato_data", e.target.value)} /></F>
                  <F label="Data de publicação"><Input type="date" value={String(val("publicacao") ?? "")} disabled={!canEdit || lock} onChange={(e) => set("publicacao", e.target.value)} /></F>
                  <F label="Meio de publicação (nome e edição)" campo="Meio de publicação" wide><Input value={String(val("publicacao_meio") ?? "")} disabled={!canEdit || lock} onChange={(e) => set("publicacao_meio", e.target.value)} /></F>
                </Grid>
              </Section>
            )}

            {step === 7 && <AcumulacaoEditor r={r} canEdit={canEdit} onSave={(sem, rows) => save({ sem_acumulacao: sem, acumulacoes: rows })} busy={busy} />}

            {step === 8 && (
              <Section title="Demonstrativo de magistério">
                {r.periodos.some((p) => p.magisterio) ? (
                  <Table><TableHeader><TableRow><TableHead>Período</TableHead><TableHead>Início</TableHead><TableHead>Fim</TableHead><TableHead className="text-right">Dias</TableHead></TableRow></TableHeader>
                    <TableBody>{r.periodos.filter((p) => p.magisterio).map((p, i) => <TableRow key={i}><TableCell>{p.descricao}</TableCell><TableCell>{br(p.inicio)}</TableCell><TableCell>{br(p.fim)}</TableCell><TableCell className="text-right">{p.dias}</TableCell></TableRow>)}</TableBody></Table>
                ) : <p className="rounded border bg-muted/30 p-3">Nenhum período de magistério. Só se preenche para aposentadoria de professor (as funções de magistério são marcadas nos períodos de tempo, na Pasta do Servidor).</p>}
              </Section>
            )}

            {step === 9 && (
              <Section title="Documentos digitalizados (Anexo II da Deliberação 260)">
                <Table><TableHeader><TableRow><TableHead className="w-20">Item</TableHead><TableHead>Documento</TableHead><TableHead className="w-28">Situação</TableHead><TableHead className="w-40" /></TableRow></TableHeader>
                  <TableBody>{r.documentos.map((d) => (
                    <TableRow key={d.codigo}><TableCell>{d.codigo}</TableCell><TableCell>{d.titulo}
                      {marking === d.codigo && <MarkPages r={r} item={d} onDone={() => { setMarking(""); refresh(); }} onCancel={() => setMarking("")} />}</TableCell>
                      <TableCell>{d.situacao === "ok" ? <Badge variant="success">localizado</Badge> : d.situacao === "faltando" ? <Badge variant="critical">faltando</Badge> : <Badge variant="neutral">opcional</Badge>}</TableCell>
                      <TableCell className="text-right">{d.situacao === "faltando" && canEdit && r.leitura && marking !== d.codigo &&
                        <Button size="sm" variant="outline" className="h-7" onClick={() => setMarking(d.codigo)}>Marcar página</Button>}</TableCell></TableRow>))}</TableBody></Table>
                <p className="text-muted-foreground">O leitor não achou algum documento (ou o classificou com outro nome)? Clique em <b>Marcar página</b> e diga em que página do processo ele está.</p>
                <p className="text-muted-foreground">Localizados nos processos lidos pelo Leitor inteligente ou na pasta de documentos do servidor. O envio ao TCE-RJ continua sendo feito no sistema do Tribunal, com assinatura digital.</p>
              </Section>
            )}

            {step === 10 && (
              <Section title="Análise da concessão (requisitos da regra × dados da remessa)">
                <div className="flex flex-wrap items-end gap-2">
                  <FormField label="Regra (fundamentação) analisada">
                    <Select className="h-8 min-w-[320px]" value={r.analise.regra?.codigo ?? ""} disabled={!canEdit || busy}
                      onChange={(e) => save({ regra_analise: e.target.value })}>
                      <option value="">— escolha a regra —</option>
                      {r.analise.regras.map((g) => <option key={g.codigo} value={g.codigo}>{g.nome} — {g.fundamento}</option>)}
                    </Select>
                  </FormField>
                  {r.analise.origem_regra && <span className="pb-2 text-muted-foreground">Regra {r.analise.origem_regra}.</span>}
                  {r.analise.data_apuracao && <span className="pb-2 text-muted-foreground">Apurado em <b>{br(r.analise.data_apuracao)}</b>.</span>}
                </div>
                {r.analise.avisos.map((a, i) => <p key={i} className="rounded border border-warning/40 bg-warning-soft/40 p-2">{a}</p>)}
                {r.analise.linhas.length > 0 && (
                  <Table><TableHeader><TableRow><TableHead>Requisito</TableHead><TableHead>Requisito legal</TableHead><TableHead>Dado da remessa</TableHead><TableHead className="w-32">Situação</TableHead></TableRow></TableHeader>
                    <TableBody>{r.analise.linhas.map((l) => (
                      <TableRow key={l.chave}><TableCell>{l.requisito}</TableCell><TableCell>{l.exigido}</TableCell><TableCell>{l.remessa}</TableCell>
                        <TableCell>{l.situacao === "Atendido" ? <Badge variant="success">Atendido</Badge> : l.situacao === "Não atendido" ? <Badge variant="critical">Não atendido</Badge> : <Badge variant="neutral">N/A</Badge>}</TableCell></TableRow>))}</TableBody></Table>
                )}
                {r.analise.atendida === true && <p className="flex items-center gap-1.5 text-success"><CheckCircle2 className="h-4 w-4" /> Todos os requisitos da regra atendidos na data de apuração.</p>}
                <p className="text-muted-foreground">{r.analise.nota} Os tempos vêm do cadastro (vínculo, CTCs, averbações e afastamentos da Pasta do Servidor) — o mesmo motor de regras da concessão.</p>
              </Section>
            )}

            {step === 11 && (
              <>
                {r.erros === 0 ? (
                  <div className="flex items-center gap-2 rounded-md border border-success-border bg-success-soft p-3 text-sm"><CheckCircle2 className="h-5 w-5 text-success" />
                    <div><b>Nenhum erro encontrado.</b> O processo está pronto para gerar os arquivos da Deliberação 260{r.alertas ? ` (${r.alertas} alerta(s) para conferir)` : ""}.</div></div>
                ) : (
                  <div className="flex items-center gap-2 rounded-md border border-critical/40 bg-critical-soft/40 p-3 text-sm"><XCircle className="h-5 w-5 text-critical" />
                    <div><b>{r.erros} erro(s)</b> impedem a remessa ao TCE-RJ{r.alertas ? ` e ${r.alertas} alerta(s)` : ""}. Clique no passo para corrigir.</div></div>
                )}
                {r.passos.slice(0, 10).filter((p) => p.criticas.length).map((p) => (
                  <div key={p.numero} className="space-y-1">
                    <button type="button" className="font-semibold text-primary underline" onClick={() => setStep(p.numero)}>Passo {p.numero} — {p.titulo}</button>
                    <Criticas list={p.criticas.map((k) => ({ ...k, passo: p.numero }))} onStep={setStep} />
                  </div>))}
                <div className="flex justify-end"><Button onClick={zip}><Download /> Gerar arquivos (ZIP)</Button></div>
              </>
            )}

            <div className="flex flex-wrap items-center justify-between gap-2 border-t pt-3">
              <Button variant="ghost" size="sm" disabled={step === 1 && !r.leitura} onClick={() => setStep(step - 1)}><ArrowLeft /> Voltar</Button>
              <div className="flex gap-2">
                {canEdit && dirty && <Button size="sm" variant="outline" disabled={busy} onClick={() => save()}>{busy ? <Loader2 className="animate-spin" /> : <Save />} Salvar</Button>}
                {step < 11 && <Button size="sm" onClick={async () => { if (dirty && canEdit) await save(); setStep(step + 1); }}>Avançar para o passo {step + 1} <ArrowRight /></Button>}
              </div>
            </div>
          </CardContent>
        </Card>

        {/* direita: o documento */}
        {viewer && (
          <Card className="min-w-0 xl:sticky xl:top-[calc(var(--topbar-height)+3.5rem)] xl:self-start">
            <CardContent className="space-y-1 p-2 text-xs">
              <div className="flex items-center justify-between gap-2 px-1"><span className="truncate font-semibold"><Eye className="mr-1 inline h-3.5 w-3.5" />{viewer.titulo} — página {viewer.page}</span>
                <Button size="sm" variant="ghost" onClick={() => setViewer(null)}>Fechar</Button></div>
              <iframe key={`${viewer.arquivo}-${viewer.page}`} title="Documento do processo" className="h-[calc(100vh-14rem)] w-full rounded border"
                src={`/api/backend/leitura/leituras/${viewer.leitura}/arquivo/${viewer.arquivo}#page=${viewer.page}&zoom=page-width`} />
            </CardContent>
          </Card>
        )}
      </div>}
    </div>
  );
}

/** Documento do Anexo II que o leitor não identificou: a equipe aponta as páginas (vale como localizado). */
function MarkPages({ r, item, onDone, onCancel }: { r: Review; item: Review["documentos"][number]; onDone: () => void; onCancel: () => void }) {
  const files = r.arquivos_processo.filter((f) => f.leitura === r.leitura);
  const [file, setFile] = useState(files[0]?.arquivo ?? "");
  const [page, setPage] = useState("");
  const [end, setEnd] = useState("");
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    try {
      await api(`leitura/leituras/${r.leitura}/manual`, { method: "POST", body: { arquivo: file, tipo: item.tipo, uso: item.uso, pagina: page, pagina_final: end || page } });
      toast.success(`${item.codigo} marcado nas páginas ${page}${end && end !== page ? `–${end}` : ""}.`);
      onDone();
    } catch (err) { toast.error((err as Error).message); } finally { setBusy(false); }
  };
  return (
    <div className="mt-2 flex flex-wrap items-end gap-2 rounded-md border border-primary/40 bg-muted/30 p-2">
      {files.length > 1 && <FormField label="Arquivo"><Select className="h-8" value={file} onChange={(e) => setFile(e.target.value)}>
        {files.map((f) => <option key={f.arquivo} value={f.arquivo}>{f.nome}</option>)}</Select></FormField>}
      <FormField label="Da página"><Input className="h-8 w-20" inputMode="numeric" value={page} onChange={(e) => setPage(e.target.value.replace(/\D/g, ""))} /></FormField>
      <FormField label="Até a página"><Input className="h-8 w-20" inputMode="numeric" value={end} placeholder={page} onChange={(e) => setEnd(e.target.value.replace(/\D/g, ""))} /></FormField>
      <Button size="sm" disabled={busy || !page} onClick={save}>{busy ? <Loader2 className="animate-spin" /> : <Check />} Gravar</Button>
      <Button size="sm" variant="ghost" onClick={onCancel}>Cancelar</Button>
      {item.uso === "atividade" && <span className="w-full text-2xs text-muted-foreground">É o contracheque de quando a servidora ainda estava em ATIVIDADE (mês anterior à aposentadoria), não o de proventos.</span>}
    </div>
  );
}

function StatusIcon({ s }: { s: "ok" | "alerta" | "erro" }) {
  return s === "ok" ? <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-success" />
    : s === "alerta" ? <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-warning" /> : <XCircle className="h-3.5 w-3.5 shrink-0 text-critical" />;
}

/** Leva a tela até o campo da crítica (e põe o cursor nele). */
function goTo(campo: string) {
  const el = document.querySelector<HTMLElement>(`[data-campo="${campo.toLowerCase().replace(/"/g, "")}"]`);
  if (!el) return;
  el.scrollIntoView({ behavior: "smooth", block: "center" });
  el.classList.add("ring-2", "ring-critical");
  setTimeout(() => el.classList.remove("ring-2", "ring-critical"), 2500);
  el.querySelector<HTMLElement>("input, select, textarea")?.focus({ preventScroll: true });
}

function Criticas({ list, onStep }: { list: Critica[]; onStep?: (n: number) => void }) {
  if (!list.length) return <p className="flex items-center gap-1.5 text-success"><Check className="h-3.5 w-3.5" /> Sem críticas neste passo.</p>;
  return (
    <ul className="space-y-1">
      {list.map((c, i) => (
        <li key={i} className={cn("flex items-start gap-2 rounded px-2 py-1", c.nivel === "erro" ? "bg-critical-soft" : "bg-warning-soft")}>
          <StatusIcon s={c.nivel} />
          <span><b>{c.nivel === "erro" ? "Erro" : "Alerta"} — <button type="button" className="underline decoration-dotted hover:text-primary" title="Ir para o campo" onClick={() => {
            if (onStep && c.passo) { onStep(c.passo); setTimeout(() => goTo(c.campo), 350); } else goTo(c.campo);
          }}>{c.campo}</button>:</b> {c.mensagem}{c.manual && <span className="text-muted-foreground"> (manual FATIMA, p. {c.manual})</span>}</span>
        </li>))}
    </ul>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return <section className="space-y-2"><h3 className="rounded bg-muted/50 px-2 py-1.5 text-sm font-semibold">{title}</h3>{children}</section>;
}
function Grid({ children }: { children: React.ReactNode }) {
  return <div className="grid gap-x-3 gap-y-2 sm:grid-cols-2 xl:grid-cols-3">{children}</div>;
}
function F({ label, hint, wide, campo, children }: { label: string; hint?: string; wide?: boolean; campo?: string; children: React.ReactNode }) {
  // data-campo = nome do campo nas críticas: clicar na crítica leva até aqui
  return <div data-campo={(campo ?? label).toLowerCase()} className={cn("rounded-md transition-shadow", wide && "sm:col-span-2 xl:col-span-3")}>
    <FormField label={label} hint={hint}>{children}</FormField></div>;
}
function Show({ label, v }: { label: string; v: unknown }) {
  return <FormField label={label}><div className={cn("flex h-9 items-center rounded-md border px-3", v ? "border-success-border bg-success-soft/30" : "border-critical/50")}>{String(v || "—")}</div></FormField>;
}

function ParcelTable({ rows }: { rows: Parcela[] }) {
  return (
    <Table><TableHeader><TableRow><TableHead>Parcela</TableHead><TableHead>Fundamentação</TableHead><TableHead>Correlação</TableHead><TableHead className="text-right">Valor (R$)</TableHead></TableRow></TableHeader>
      <TableBody>{rows.map((p, i) => <TableRow key={i}><TableCell>{p.nome}</TableCell><TableCell>{p.fundamentacao || <span className="text-critical">falta</span>}</TableCell><TableCell>{p.correlacao || <span className="text-critical">falta</span>}</TableCell><TableCell className="text-right">{brl(p.valor)}</TableCell></TableRow>)}
        <TableRow><TableCell colSpan={3} className="font-semibold">Total</TableCell><TableCell className="text-right font-semibold">{brl(rows.reduce((s, p) => s + Number(p.valor), 0))}</TableCell></TableRow></TableBody></Table>
  );
}

function ProventosEditor({ r, canEdit, onSave, busy }: { r: Review; canEdit: boolean; onSave: (rows: Parcela[]) => void; busy: boolean }) {
  const [rows, setRows] = useState<Parcela[]>(r.dados.proventos);
  useEffect(() => setRows(r.dados.proventos), [r.dados.proventos]);
  const total = useMemo(() => rows.reduce((s, p) => s + Number(String(p.valor).replace(",", ".") || 0), 0), [rows]);
  const setRow = (i: number, k: keyof Parcela, v: string) => setRows((rs) => rs.map((x, j) => (j === i ? { ...x, [k]: v } : x)));
  return (
    <Section title="Parcelas que integram o ato de fixação dos proventos">
      <Table>
        <TableHeader><TableRow><TableHead>Parcela</TableHead><TableHead className="w-20">%</TableHead><TableHead className="w-24">Fator prop.</TableHead><TableHead>Fundamentação legal</TableHead><TableHead className="w-36">Correlação</TableHead><TableHead className="w-28 text-right">Valor (R$)</TableHead><TableHead className="w-10" /></TableRow></TableHeader>
        <TableBody>
          {rows.map((p, i) => (
            <TableRow key={i}>
              <TableCell><Input className="h-7" value={p.nome} maxLength={60} disabled={!canEdit} onChange={(e) => setRow(i, "nome", e.target.value)} /></TableCell>
              <TableCell><Input className="h-7" value={p.percentual ?? ""} disabled={!canEdit} onChange={(e) => setRow(i, "percentual", e.target.value)} /></TableCell>
              <TableCell><Input className="h-7" value={p.fator ?? ""} disabled={!canEdit} onChange={(e) => setRow(i, "fator", e.target.value)} /></TableCell>
              <TableCell><Input className={cn("h-7", !p.fundamentacao && "border-critical/60")} maxLength={100} value={p.fundamentacao} disabled={!canEdit} onChange={(e) => setRow(i, "fundamentacao", e.target.value)} /></TableCell>
              <TableCell><Select className={cn("h-7", !p.correlacao && "border-critical/60")} value={p.correlacao} disabled={!canEdit} onChange={(e) => setRow(i, "correlacao", e.target.value)}>
                <option value="">Selecione…</option>{CORRELACAO.map((c) => <option key={c} value={c}>{c}</option>)}</Select></TableCell>
              <TableCell><Input className="h-7 text-right" inputMode="decimal" value={p.valor} disabled={!canEdit} onChange={(e) => setRow(i, "valor", e.target.value)} /></TableCell>
              <TableCell>{canEdit && <Button size="icon" variant="ghost" onClick={() => setRows((rs) => rs.filter((_, j) => j !== i))}><Trash2 /></Button>}</TableCell>
            </TableRow>))}
          <TableRow><TableCell colSpan={5} className="font-semibold">Valor total dos proventos</TableCell><TableCell className="text-right font-semibold">{brl(total)}</TableCell><TableCell /></TableRow>
        </TableBody>
      </Table>
      {canEdit && (
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="ghost" onClick={() => setRows((rs) => [...rs, { nome: "", valor: "", fundamentacao: "", correlacao: "" }])}><Plus /> Incluir parcela</Button>
          {r.media_pela_media && <Button size="sm" variant="ghost" onClick={() => setRows((rs) => rs.length === 1 ? [{ ...rs[0], nome: "Parcela Única (MÉDIA)", correlacao: rs[0].correlacao || "Média" }] : rs)}
            title="Proventos pela média: o manual pede o nome 'Parcela Única (MÉDIA)'">Renomear para “Parcela Única (MÉDIA)”</Button>}
          <Button size="sm" disabled={busy} onClick={() => onSave(rows)}>{busy ? <Loader2 className="animate-spin" /> : <Save />} Salvar parcelas</Button>
        </div>)}
      {!canEdit && <p className="text-muted-foreground">Proventos fixados no cálculo do SIST (só leitura).</p>}
    </Section>
  );
}

function AcumulacaoEditor({ r, canEdit, onSave, busy }: { r: Review; canEdit: boolean; onSave: (sem: boolean, rows: Record<string, string>[]) => void; busy: boolean }) {
  const [sem, setSem] = useState(Boolean(r.dados.sem_acumulacao));
  const [rows, setRows] = useState<Record<string, string>[]>(r.dados.acumulacoes);
  const cols: [string, string, number][] = [["orgao", "Órgão / entidade", 50], ["matricula", "Matrícula", 10], ["municipio", "Ente federativo", 30], ["cargo", "Cargo", 50]];
  const lida = r.acumulacao_lida ?? {};
  return (
    <Section title="Acumulação de cargo, emprego, função ou proventos">
      {lida.acumula && (
        <div className="space-y-1 rounded-md border border-warning bg-warning-soft/40 p-2">
          <div><b>A declaração do servidor{lida.pagina ? ` (p. ${lida.pagina})` : ""} informa que ele ACUMULA</b> cargo, emprego ou proventos.
            {lida.trecho && <span className="text-muted-foreground"> “{lida.trecho}”</span>}</div>
          {(lida.outras_matriculas ?? []).length > 0 && canEdit && (
            <div className="flex flex-wrap items-center gap-2">Matrícula(s) do outro cargo lida(s) no processo:
              {lida.outras_matriculas!.map((m) => (
                <Button key={m} size="sm" variant="outline" className="h-7" disabled={rows.some((x) => x.matricula === m)}
                  onClick={() => { setSem(false); setRows((rs) => [...rs, { matricula: m, orgao: String(r.dados.orgao || "").slice(0, 50) }]); }}>
                  <Plus /> Incluir matrícula {m}</Button>))}
              <span className="text-muted-foreground">(complete órgão, ente e cargo do outro vínculo)</span>
            </div>)}
        </div>)}
      <div className="flex gap-4">
        <label className="flex items-center gap-2"><input type="radio" checked={sem} disabled={!canEdit} onChange={() => { setSem(true); setRows([]); }} /> Não há acumulação a ser cadastrada</label>
        <label className="flex items-center gap-2"><input type="radio" checked={!sem} disabled={!canEdit} onChange={() => setSem(false)} /> Há acumulação</label>
      </div>
      {!sem && (
        <>
          {rows.map((row, i) => (
            <div key={i} className="flex flex-wrap items-end gap-2">
              {cols.map(([k, l, n]) => <FormField key={k} label={l}><Input className="h-8 w-44" maxLength={n} value={row[k] ?? ""} disabled={!canEdit} onChange={(e) => setRows((rs) => rs.map((x, j) => (j === i ? { ...x, [k]: e.target.value } : x)))} /></FormField>)}
              {canEdit && <Button size="icon" variant="ghost" onClick={() => setRows((rs) => rs.filter((_, j) => j !== i))}><Trash2 /></Button>}
            </div>))}
          {canEdit && <Button size="sm" variant="ghost" onClick={() => setRows((rs) => [...rs, {}])}><Plus /> Incluir acumulação</Button>}
        </>)}
      {canEdit && <div><Button size="sm" disabled={busy} onClick={() => onSave(sem, sem ? [] : rows)}>{busy ? <Loader2 className="animate-spin" /> : <Save />} Salvar acumulação</Button></div>}
      <p className="text-muted-foreground">Confira com a Declaração de acumulação (ou não) do servidor — documento II.07.</p>
    </Section>
  );
}

/** Tempos fictos (férias e licenças-prêmio não gozadas contadas em dobro, só antes de 16/12/1998). */
function FictoEditor({ id, info, canEdit, onDone }: { id: string; info: Info; canEdit: boolean; onDone: () => void }) {
  const [fer, setFer] = useState(info.ficto_ferias);
  const [lic, setLic] = useState(info.ficto_licencas);
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    try {
      await api(`concessoes/${id}/deliberacao260/dados`, { method: "POST", body: { modalidade: info.modalidade, ficto_ferias: fer, ficto_licencas: lic, acumulacoes: info.acumulacoes } });
      toast.success("Tempos fictos salvos.");
      onDone();
    } catch (err) { toast.error((err as Error).message); } finally { setBusy(false); }
  };
  return (
    <Section title="Tempos fictos (contados em dobro, só antes de 16/12/1998)">
      <div className="font-medium">Férias não gozadas</div>
      {fer.map((row, i) => (
        <div key={i} className="flex items-end gap-2">
          <FormField label="Data da aquisição"><Input type="date" className="h-8 w-44" value={row.competencia ?? ""} disabled={!canEdit} onChange={(e) => setFer((rs) => rs.map((x, j) => (j === i ? { ...x, competencia: e.target.value } : x)))} /></FormField>
          {canEdit && <Button size="icon" variant="ghost" onClick={() => setFer((rs) => rs.filter((_, j) => j !== i))}><Trash2 /></Button>}
        </div>))}
      {canEdit && <Button size="sm" variant="ghost" onClick={() => setFer((rs) => [...rs, {}])}><Plus /> Incluir férias</Button>}
      <div className="font-medium">Licenças-prêmio / especiais não gozadas</div>
      {lic.map((row, i) => (
        <div key={i} className="flex flex-wrap items-end gap-2">
          {([["inicio", "Início do período aquisitivo", "date"], ["fim", "Término", "date"], ["periodos", "Nº de períodos", "text"], ["premio_dias", "Dias por período", "text"]] as const).map(([k, l, t]) => (
            <FormField key={k} label={l}><Input type={t} className="h-8 w-40" value={row[k] ?? ""} disabled={!canEdit} onChange={(e) => setLic((rs) => rs.map((x, j) => (j === i ? { ...x, [k]: e.target.value } : x)))} /></FormField>))}
          {canEdit && <Button size="icon" variant="ghost" onClick={() => setLic((rs) => rs.filter((_, j) => j !== i))}><Trash2 /></Button>}
        </div>))}
      {canEdit && <div className="flex gap-2"><Button size="sm" variant="ghost" onClick={() => setLic((rs) => [...rs, {}])}><Plus /> Incluir licença</Button>
        <Button size="sm" disabled={busy} onClick={save}>{busy ? <Loader2 className="animate-spin" /> : <Save />} Salvar tempos fictos</Button></div>}
    </Section>
  );
}

function StepZero({ active, done, onClick, disabled }: { active: boolean; done?: boolean; onClick?: () => void; disabled?: boolean }) {
  return (
    <li className="flex flex-1 flex-col items-center">
      <button type="button" disabled={disabled} onClick={onClick} className="group flex flex-col items-center gap-1 text-center">
        <span className={cn("flex h-9 w-9 items-center justify-center rounded-full border-2 text-sm font-semibold",
          active ? "border-primary bg-primary text-primary-foreground" : done ? "border-success text-success" : "bg-card")}>0</span>
        <span className={cn("max-w-[96px] text-[11px] leading-tight", active ? "font-semibold text-primary" : "text-muted-foreground")}>Leitura do processo</span>
      </button>
    </li>
  );
}

/** Passo 0 de um processo NOVO (ainda sem concessão): a leitura do PDF. Implantado, segue para o Passo 1. */
export function Del260Reading({ jobId }: { jobId: string }) {
  const router = useRouter();
  const job = useSWR<{ id: string; title: string; status: string; status_display: string; concession: string | null; person_name: string }>(`leitura/leituras/${jobId}`, fetcher);
  const cid = job.data?.concession;
  const lendo = job.data?.status === "LENDO";
  return (
    <div className="space-y-3">
      <PageHeader title={`Remessa do TCE — ${job.data?.person_name || job.data?.title || "novo processo"}`}
        description="Siga o checklist do FATIMA: cada dado vem dos documentos do servidor (busca) ou é digitado quando a página está ilegível. No fim, baixe os arquivos para o Importar Arquivos."
        breadcrumb={[{ label: "Deliberação 260 (TCE-RJ)", href: "/deliberacao260" }, { label: job.data?.title ?? "" }]}
        actions={cid ? <Button size="sm" variant="outline" onClick={() => router.push(`/deliberacao260/${cid}`)}>Abrir a aposentadoria implantada <ArrowRight /></Button> : undefined} />
      {lendo ? <ReadingProgress jobId={jobId} onDone={() => job.mutate()} /> : job.data ? <RemessaTce jobId={jobId} onReread={() => job.mutate()} /> : null}
    </div>
  );
}

type Excluir = { tipo: "leitura" | "processo"; id: string; nome: string };

/** Exclui da lista um processo lançado em teste ou por engano: leitura sem processo (arquivada) ou processo
 * implantado de processo digitalizado (apagado com senha e motivo; a auditoria guarda o registro). */
function DeleteDialog({ alvo, onClose, onDone }: { alvo: Excluir; onClose: () => void; onDone: () => void }) {
  const [pw, setPw] = useState("");
  const [motivo, setMotivo] = useState("");
  const [busy, setBusy] = useState(false);
  const processo = alvo.tipo === "processo";
  const ok = motivo.trim().length >= 5 && (!processo || pw);
  const go = async () => {
    setBusy(true);
    try {
      if (processo) await api(`concessoes/${alvo.id}/excluir`, { method: "POST", body: { password: pw, motivo } });
      else await api(`leitura/leituras/${alvo.id}/excluir`, { method: "POST", body: { motivo } });
      toast.success(`${alvo.nome} excluído da lista.`);
      onDone(); onClose();
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "Não foi possível excluir.");
    } finally { setBusy(false); }
  };
  return (
    <Dialog open onOpenChange={(v) => !v && !busy && onClose()}>
      <DialogContent size="sm">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2"><Trash2 className="h-4 w-4 text-destructive" /> Excluir {alvo.nome}</DialogTitle>
          <DialogDescription asChild>
            {processo ? (
              <div>Apaga a aposentadoria registrada, as parcelas, os dados dos passos 1 a 10 e o processo do Protocolo criado na
                implantação; o vínculo volta a ATIVO. O cadastro da pessoa, os documentos da pasta e os PDFs lidos ficam guardados.
                Não pode ser desfeito (fica registrado na auditoria).</div>
            ) : (
              <div>A leitura sai da lista. Os PDFs continuam guardados (Leitura inteligente › Mostrar antigas).</div>
            )}
          </DialogDescription>
        </DialogHeader>
        <DialogBody className="space-y-3">
          <label className="block space-y-1 text-xs"><span className="font-medium">Motivo</span>
            <Input autoFocus value={motivo} placeholder="Ex.: lançado em teste" onChange={(e) => setMotivo(e.target.value)} /></label>
          {processo && (
            <label className="block space-y-1 text-xs"><span className="font-medium">Sua senha (assinatura eletrônica)</span>
              <Input type="password" autoComplete="current-password" value={pw} onChange={(e) => setPw(e.target.value)} /></label>)}
        </DialogBody>
        <DialogFooter>
          <Button variant="outline" onClick={onClose} disabled={busy}>Cancelar</Button>
          <Button variant="destructive" disabled={!ok || busy} onClick={go}>{busy ? <Loader2 className="animate-spin" /> : <Trash2 />} Excluir</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

type JobRow = { id: string; title: string; status: string; status_display: string; person_name: string; concession: string | null; created_at: string; archived?: boolean;
  remessa_concluida_em?: string | null; mode?: "LEITOR" | "DIGITACAO"; preenchimento?: { obrigatorios: number; preenchidos: number; pct: number };
  arquivos_gerados_em?: string | null; servidor?: string; processo_numero?: string };

const dia = (iso?: string | null) => (iso ? new Date(iso).toLocaleDateString("pt-BR", { day: "2-digit", month: "2-digit" }) : "");
const TINT = { pdf: "border-info-border bg-info-soft text-info", dig: "border-primary/20 bg-primary-soft text-primary" };

/** Página principal da Deliberação 260: escolher como montar a remessa (PDF ou digitação) e a lista das remessas criadas. */
export function Del260List() {
  const router = useRouter();
  const { can } = useSession();
  const conc = useSWR<{ results: (Concession & { stage: string; validity_date: string | null })[] }>("concessoes?kind=APOSENTADORIA&page_size=100", fetcher);
  const jobs = useSWR<{ results: JobRow[] }>("leitura/leituras?page_size=50", fetcher);
  const forma = useSWR<{ forma: "AMBOS" | "DIGITACAO" | "LEITOR" }>("leitura/leituras/forma-trabalho", fetcher).data?.forma;
  const done = (conc.data?.results ?? []).filter((c) => ["IMPLANTADO", "REGISTRADO", "PUBLICADO", "ATO_EMITIDO"].includes(c.stage));
  const reading = (jobs.data?.results ?? []).filter((j) => !j.concession && !j.archived && j.status !== "DESCARTADO")
    .sort((a, b) => Number(!!a.remessa_concluida_em) - Number(!!b.remessa_concluida_em));  // em andamento primeiro
  const [alvo, setAlvo] = useState<Excluir | null>(null);
  const canNew = can("concessao.leitura", "incluir");
  const canJob = can("concessao.leitura", "editar");
  const canProc = can("concessao.implantacao", "aprovar");
  const salariosOnly = (j: JobRow) => j.title.startsWith("Salários de contribuição");
  const situacao = (j: JobRow): [string, "success" | "info" | "warning"] => (j.remessa_concluida_em ? ["Concluída", "success"]
    : j.status === "LENDO" ? ["Lendo documentos", "info"] : j.arquivos_gerados_em ? ["Arquivos gerados", "success"] : ["Em andamento", "warning"]);
  const href = (j: JobRow) => (j.mode === "DIGITACAO" ? `/deliberacao260/digitacao/${j.id}`
    : salariosOnly(j) ? `/deliberacao260/salarios/${j.id}` : `/deliberacao260/leitura/${j.id}`);
  return (
    <>
      <PageHeader title="Deliberação 260 (TCE-RJ)" description="Remessas de aposentadoria para o TCE-RJ, no padrão do FATIMA."
        breadcrumb={[{ label: "Deliberação 260 (TCE-RJ)" }, { label: "Processos" }]} />
      {can("concessao.rpps_config") && <RppsReadyBanner />}
      {canNew && forma && (
        <Card className="mb-4"><CardContent className="space-y-3 p-4">
          <div>
            <h2 className="text-base font-semibold">Nova remessa</h2>
            <p className="text-sm text-muted-foreground">Como você quer montar a remessa deste servidor?</p>
          </div>
          <div className={cn("grid gap-3", forma === "AMBOS" && "md:grid-cols-2")}>
            {forma !== "DIGITACAO" && (
              <ChoiceCard icon={<FileSearch className="h-5 w-5" />} title="Tenho o processo em PDF"
                text="O sistema lê os documentos e mostra cada dado com a página de onde saiu. Você confere, marca na página ou digita o que faltar."
                hint="Indicado para processo digitalizado" action={<><Upload /> Enviar PDF</>} onClick={() => router.push("/deliberacao260/nova/pdf")} />)}
            {forma !== "LEITOR" && (
              <ChoiceCard icon={<Keyboard className="h-5 w-5" />} title="Vou digitar os dados"
                text="Formulário passo a passo, na ordem do FATIMA, com explicação em cada campo. Salários pela planilha da folha."
                hint="Indicado quando os dados estão no sistema do RPPS" action={<><Pencil /> Começar digitação</>} onClick={() => router.push("/deliberacao260/nova/digitacao")} />)}
          </div>
        </CardContent></Card>)}
      <Card>
        <div className="px-4 pt-4 text-base font-semibold">Remessas criadas</div>
        <Table>
          <TableHeader><TableRow><TableHead>Servidor / processo</TableHead><TableHead>Origem dos dados</TableHead><TableHead>Situação</TableHead>
            <TableHead className="w-32">Preenchido</TableHead><TableHead className="w-36" /></TableRow></TableHeader>
          <TableBody>
            {(!conc.data || !jobs.data) && <TableRow><TableCell colSpan={5}><Loader2 className="animate-spin" /></TableCell></TableRow>}
            {reading.map((j) => {
              const [sit, tone] = situacao(j);
              const p = j.preenchimento;
              return (
                <TableRow key={j.id}>
                  <TableCell><div className="font-medium">{j.servidor || j.person_name || j.title}</div>
                    <div className="text-2xs text-muted-foreground">{[j.processo_numero && `Proc. ${j.processo_numero}`, (j.servidor || j.person_name) && j.title !== j.servidor ? j.title : "",
                      `criada ${dia(j.created_at)}`].filter(Boolean).join(" · ")}</div></TableCell>
                  <TableCell>{j.mode === "DIGITACAO"
                    ? <span className={cn("inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-xs", TINT.dig)}><Keyboard className="h-3.5 w-3.5" /> Digitada</span>
                    : <span className={cn("inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-xs", TINT.pdf)}><FileSearch className="h-3.5 w-3.5" /> Importada (PDF){salariosOnly(j) ? " — só salários" : ""}</span>}</TableCell>
                  <TableCell><Badge variant={tone}>{sit}</Badge>
                    {j.arquivos_gerados_em && !j.remessa_concluida_em && <div className="text-2xs text-muted-foreground">em {dia(j.arquivos_gerados_em)}</div>}</TableCell>
                  <TableCell>{p && !salariosOnly(j) && j.status !== "LENDO" ? (
                    <div className="flex items-center gap-1.5" title={`${p.preenchidos} de ${p.obrigatorios} dados obrigatórios`}>
                      <div className="h-1.5 w-14 overflow-hidden rounded-full bg-muted"><div className={cn("h-full rounded-full", p.pct === 100 ? "bg-success" : "bg-primary")} style={{ width: `${p.pct}%` }} /></div>
                      <span className="text-2xs tabular-nums text-muted-foreground">{p.pct}%</span>
                    </div>) : <span className="text-muted-foreground">—</span>}</TableCell>
                  <TableCell className="text-right"><div className="flex justify-end gap-1.5">
                    <Button size="sm" variant="outline" asChild><Link href={href(j)}>Abrir</Link></Button>
                    {canJob && <Button size="sm" variant="ghost" title="Excluir" aria-label={`Excluir ${j.title}`} onClick={() => setAlvo({ tipo: "leitura", id: j.id, nome: j.title })}><Trash2 className="text-destructive" /></Button>}
                  </div></TableCell>
                </TableRow>);
            })}
            {done.map((c) => (
              <TableRow key={c.id}>
                <TableCell><div className="font-medium">{c.person_name}</div><div className="text-2xs text-muted-foreground">Proc. {c.process_code}</div></TableCell>
                <TableCell><span className={cn("inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-xs", TINT.pdf)}><FileSearch className="h-3.5 w-3.5" /> Importada (PDF) — implantada</span></TableCell>
                <TableCell><Badge variant="success">Passos 1–10 · {c.stage_display}</Badge></TableCell>
                <TableCell><span className="text-muted-foreground">—</span></TableCell>
                <TableCell className="text-right"><div className="flex justify-end gap-1.5">
                  <Button size="sm" variant="outline" asChild><Link href={`/deliberacao260/${c.id}`}>Abrir</Link></Button>
                  {canProc && <Button size="sm" variant="ghost" title="Excluir" aria-label={`Excluir ${c.process_code}`} onClick={() => setAlvo({ tipo: "processo", id: c.id, nome: c.process_code })}><Trash2 className="text-destructive" /></Button>}
                </div></TableCell>
              </TableRow>))}
            {conc.data && jobs.data && reading.length + done.length === 0 && (
              <TableRow><TableCell colSpan={5} className="text-muted-foreground">Nenhuma remessa ainda. Escolha acima como montar a primeira.</TableCell></TableRow>)}
          </TableBody>
        </Table>
      </Card>
      {alvo && <DeleteDialog alvo={alvo} onClose={() => setAlvo(null)} onDone={() => { conc.mutate(); jobs.mutate(); }} />}
    </>
  );
}

function ChoiceCard({ icon, title, text, hint, action, onClick }: { icon: React.ReactNode; title: string; text: string; hint: string; action: React.ReactNode; onClick: () => void }) {
  return (
    <div className="flex flex-col rounded-lg border p-4">
      <div className="flex items-center gap-2 font-semibold"><span className="text-primary">{icon}</span>{title}</div>
      <p className="mt-1.5 text-sm text-muted-foreground">{text}</p>
      <p className="mb-3 mt-1 text-2xs text-muted-foreground">{hint}</p>
      <Button variant="outline" className="mt-auto w-fit" onClick={onClick}>{action}</Button>
    </div>
  );
}

/** Nova remessa com o processo em PDF: identificação e envio dos arquivos (depois abre a leitura). */
export function NewPdfRemessa() {
  const router = useRouter();
  return (
    <>
      <PageHeader title="Nova remessa — processo em PDF" description="Envie o processo inteiro (um PDF ou vários). O sistema lê as páginas e abre o checklist do FATIMA para você conferir."
        breadcrumb={[{ label: "Deliberação 260 (TCE-RJ)", href: "/deliberacao260" }, { label: "Nova remessa (PDF)" }]} />
      <div className="grid max-w-4xl gap-4 md:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <NewJob onCreated={(jid) => router.push(`/deliberacao260/leitura/${jid}`)} />
        <div className="space-y-3">
          <Card><CardContent className="space-y-1.5 p-4 text-xs text-muted-foreground">
            <div className="text-sm font-semibold text-foreground">Como funciona</div>
            <p>1. Dê uma descrição (nome do servidor ou nº do processo) e escolha os PDFs.</p>
            <p>2. O sistema lê cada página — digitalizadas levam alguns segundos.</p>
            <p>3. Abre o checklist: cada dado vem com a página de onde saiu. Confira, marque na página ou digite o que faltar.</p>
          </CardContent></Card>
          <SalaryOnlyUpload />
        </div>
      </div>
    </>
  );
}

/** Nova remessa por digitação: nome do servidor e nº do processo; cria e abre o passo 1. */
export function NewTypedRemessa() {
  const router = useRouter();
  const [nome, setNome] = useState("");
  const [proc, setProc] = useState("");
  const [busy, setBusy] = useState(false);
  const ok = nome.trim().length >= 3;
  const go = async () => {
    if (!ok) { toast.error("Informe o nome do servidor."); return; }
    setBusy(true);
    try {
      const r = await api<{ id: string }>("leitura/leituras", { method: "POST", body: { forma: "DIGITACAO", titulo: nome.trim() } });
      const base = `leitura/leituras/${r.id}`;
      await api(`${base}/digitar`, { method: "POST", body: { item: "servidor.nome", valor: nome.trim() } });
      if (proc.trim()) await api(`${base}/digitar`, { method: "POST", body: { item: "processo.numero", valor: proc.trim() } });
      router.push(`/deliberacao260/digitacao/${r.id}`);
    } catch (e) { toast.error((e as Error).message); setBusy(false); }
  };
  return (
    <>
      <PageHeader title="Nova remessa — digitação" description="Sem o processo em PDF: os dados são digitados num formulário passo a passo, na ordem do FATIMA, com explicação em cada campo."
        breadcrumb={[{ label: "Deliberação 260 (TCE-RJ)", href: "/deliberacao260" }, { label: "Nova remessa (digitação)" }]} />
      <Card className="max-w-xl"><CardContent className="space-y-3 p-4">
        <FormField label="Nome do servidor" htmlFor="nova-nome" required><Input id="nova-nome" autoFocus value={nome} onChange={(e) => setNome(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && go()} placeholder="Nome completo, como na portaria" /></FormField>
        <FormField label="Nº do processo na origem" htmlFor="nova-proc" hint="Igual ao cadastrado no FATIMA. Pode ser informado depois.">
          <Input id="nova-proc" value={proc} onChange={(e) => setProc(e.target.value)} onKeyDown={(e) => e.key === "Enter" && go()} placeholder="158/2025" /></FormField>
        <div className="flex justify-between gap-2">
          <Button variant="outline" asChild><Link href="/deliberacao260"><ArrowLeft /> Voltar</Link></Button>
          <Button disabled={busy} onClick={go}>{busy ? <Loader2 className="animate-spin" /> : <Pencil />} Começar digitação</Button>
        </div>
      </CardContent></Card>
    </>
  );
}
