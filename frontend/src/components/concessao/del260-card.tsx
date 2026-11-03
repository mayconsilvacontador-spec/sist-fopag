"use client";

/** Arquivos de importação da Deliberação TCE-RJ 260 (SIGFIS, leiaute 2014): conferência, dados complementares e ZIP. */
import { useRef, useState } from "react";
import Link from "next/link";
import useSWR from "swr";
import { toast } from "sonner";
import { Download, FileText, FileUp, Loader2, Plus, Trash2 } from "lucide-react";

import { FormField } from "@/components/shared/form-field";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { api, download, fetcher } from "@/lib/api";

type Row = Record<string, string>;
export type Info = {
  faltando: string[]; avisos: string[]; arquivos: Record<string, number>; previa: Record<string, string[]>;
  modalidade_sugerida: string; modalidade: string; modalidades: Record<string, string>;
  ficto_ferias: Row[]; ficto_licencas: Row[]; acumulacoes: Row[];
  vinculo: {
    atual: string; opcoes: { id: string; rotulo: string }[]; orgaos: { id: string; nome: string; sigfis: string }[];
    sugestao: Record<string, string>; sigfis_ug: string; sigfis_ug_sugerido: { codigo?: string; origem?: string };
  };
  pessoa: string; salarios: number; ultima_remuneracao: { nome: string; valor: string }[];
};

const LISTS: { key: "ficto_ferias" | "ficto_licencas" | "acumulacoes"; title: string; hint: string; cols: [string, string, string?][] }[] = [
  { key: "ficto_ferias", title: "Férias não gozadas contadas em dobro (FictoFer)", hint: "Só períodos aquisitivos anteriores a 16/12/1998.",
    cols: [["competencia", "Data de aquisição", "date"]] },
  { key: "ficto_licencas", title: "Licenças-prêmio não gozadas contadas em dobro (FictoLic)", hint: "Anteriores a 16/12/1998.",
    cols: [["inicio", "Início", "date"], ["fim", "Término", "date"], ["periodos", "Nº de períodos"], ["premio_dias", "Dias por período"]] },
  { key: "acumulacoes", title: "Acumulações de cargo ou proventos (Acumula)", hint: "Deixe vazio se o servidor declarou que não acumula.",
    cols: [["orgao", "Órgão / entidade"], ["matricula", "Matrícula"], ["municipio", "Município"], ["cargo", "Cargo"]] },
];

export function Del260Card({ id, canEdit }: { id: string; canEdit: boolean }) {
  const { data, mutate } = useSWR<Info>(`concessoes/${id}/deliberacao260`, fetcher);
  const [form, setForm] = useState<Pick<Info, "modalidade" | "ficto_ferias" | "ficto_licencas" | "acumulacoes"> | null>(null);
  const [busy, setBusy] = useState(false);
  if (!data) return null;
  const edit = form ?? { modalidade: data.modalidade, ficto_ferias: data.ficto_ferias, ficto_licencas: data.ficto_licencas, acumulacoes: data.acumulacoes };
  const files = Object.entries(data.arquivos);

  const save = async () => {
    setBusy(true);
    try {
      await api(`concessoes/${id}/deliberacao260/dados`, { method: "POST", body: edit });
      toast.success("Dados da Deliberação 260 salvos.");
      setForm(null);
      mutate();
    } catch (err) { toast.error((err as Error).message); } finally { setBusy(false); }
  };
  const baixar = () => download(`concessoes/${id}/deliberacao260/zip`, "Deliberacao260.zip").catch((e) => toast.error((e as Error).message));

  return (
    <Card id="deliberacao260" className="scroll-mt-28">
      <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2 space-y-0">
        <CardTitle className="flex items-center gap-2"><FileText className="h-4 w-4" /> Deliberação 260 — arquivos do SIGFIS</CardTitle>
        <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="outline" asChild><Link href={`/deliberacao260/${id}`}>Conferir passo a passo (críticas do TCE)</Link></Button>
        <Button size="sm" onClick={baixar} disabled={data.faltando.length > 0}
          title={data.faltando.length ? "Complete o que falta (logo abaixo) para liberar" : undefined}><Download /> Gerar arquivos da Deliberação 260 (ZIP)</Button>
        </div>
      </CardHeader>
      <CardContent className="space-y-3 text-xs">
        <p className="text-muted-foreground">Leiaute oficial do TCE-RJ “Arquivos de Importação — versão 2014 (servidores civis)”. O ZIP traz os arquivos
          na ordem de importação, em Latin-1 com CR+LF, e um LEIA-ME. Gerar não é enviar: registre o envio e o julgamento no quadro do TCE.</p>
        {data.faltando.length > 0 && (
          <div className="rounded border border-critical/40 bg-critical-soft/40 p-2"><b>Falta para gerar:</b>
            <ul className="ml-4 list-disc">{data.faltando.map((m) => <li key={m}>{m}</li>)}</ul>
            {canEdit && <CompleteForm id={id} info={data} onDone={() => mutate()} />}</div>
        )}
        {data.avisos.length > 0 && (
          <div className="rounded border border-warning bg-warning-soft/40 p-2"><b>Avisos:</b>
            <ul className="ml-4 list-disc">{data.avisos.map((m) => <li key={m}>{m}</li>)}</ul></div>
        )}
        {files.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {files.map(([name, n]) => <Badge key={name} variant="neutral" title={(data.previa[name] ?? []).join("\n")}>{name} · {n} linha(s)</Badge>)}
          </div>
        )}
        <SalaryImport info={data} canEdit={canEdit} onDone={() => mutate()} />
        <LastPay id={id} info={data} canEdit={canEdit} onDone={() => mutate()} />
        <div className="rounded-md border p-3">
          <div className="mb-2 font-semibold">Dados complementares (não vêm do cadastro)</div>
          <FormField label="Modalidade no TCE-RJ" htmlFor="d260-mod" className="max-w-md"
            hint={data.modalidade_sugerida ? `Sugerida pelo sistema: ${data.modalidade_sugerida} — ${data.modalidades[data.modalidade_sugerida]}` : "O sistema não conseguiu sugerir: escolha."}>
            <Select id="d260-mod" value={edit.modalidade} disabled={!canEdit} onChange={(e) => setForm({ ...edit, modalidade: e.target.value })}>
              <option value="">Usar a sugerida</option>
              {Object.entries(data.modalidades).map(([k, v]) => <option key={k} value={k}>{k} — {v}</option>)}
            </Select>
          </FormField>
          {LISTS.map((l) => (
            <div key={l.key} className="mt-3">
              <div className="flex items-center gap-2"><span className="font-medium">{l.title}</span><span className="text-muted-foreground">{l.hint}</span></div>
              {edit[l.key].map((row, i) => (
                <div key={i} className="mt-1 flex flex-wrap items-end gap-2">
                  {l.cols.map(([k, label, type]) => (
                    <FormField key={k} label={label} htmlFor={`${l.key}-${i}-${k}`}>
                      <Input id={`${l.key}-${i}-${k}`} type={type ?? "text"} value={row[k] ?? ""} disabled={!canEdit} className="h-8 w-40"
                        onChange={(e) => setForm({ ...edit, [l.key]: edit[l.key].map((r, j) => (j === i ? { ...r, [k]: e.target.value } : r)) })} />
                    </FormField>
                  ))}
                  {canEdit && <Button size="icon" variant="ghost" onClick={() => setForm({ ...edit, [l.key]: edit[l.key].filter((_, j) => j !== i) })}><Trash2 /></Button>}
                </div>
              ))}
              {canEdit && <Button size="sm" variant="ghost" className="mt-1 h-7" onClick={() => setForm({ ...edit, [l.key]: [...edit[l.key], {}] })}><Plus /> Incluir</Button>}
            </div>
          ))}
          {canEdit && form && <div className="mt-3"><Button size="sm" onClick={save} disabled={busy}>Salvar dados complementares</Button></div>}
        </div>
      </CardContent>
    </Card>
  );
}


/** Completa ali mesmo o que impede gerar o ZIP: código SIGFIS da unidade gestora, vínculo (órgão e matrícula) e
 *  código SIGFIS do órgão. O vínculo novo já nasce encerrado pela aposentadoria, com os dados lidos do processo. */
export function CompleteForm({ id, info, onDone }: { id: string; info: Info; onDone: () => void }) {
  const v = info.vinculo;
  const [f, setF] = useState<Row>({
    sigfis_ug: v.sigfis_ug || v.sigfis_ug_sugerido?.codigo || "", vinculo: v.opcoes[0]?.id ?? "", orgao: "", matricula: v.sugestao.matricula ?? "",
    cargo: v.sugestao.cargo ?? "", admissao: v.sugestao.admissao ?? "", nivel: v.sugestao.nivel ?? "", sigfis_orgao: "",
  });
  const [busy, setBusy] = useState(false);
  const set = (k: string, val: string) => setF((x) => ({ ...x, [k]: val }));
  const novo = !v.atual && !f.vinculo;
  const organ = v.orgaos.find((o) => o.id === f.orgao);
  const missOrganCode = info.faltando.some((m) => m.startsWith("Código SIGFIS do órgão")) || (novo && organ && !organ.sigfis);
  const save = async () => {
    setBusy(true);
    try {
      const body: Row = { sigfis_ug: f.sigfis_ug, sigfis_orgao: f.sigfis_orgao };
      if (!v.atual) Object.assign(body, f.vinculo ? { vinculo: f.vinculo } : { orgao: f.orgao, matricula: f.matricula, cargo: f.cargo, admissao: f.admissao, nivel: f.nivel });
      const r = await api<{ faltando: string[] }>(`concessoes/${id}/deliberacao260/completar`, { method: "POST", body });
      toast.success(r.faltando.length ? "Gravado. Ainda falta: " + r.faltando.join(" ") : "Pronto: os arquivos já podem ser gerados.");
      onDone();
    } catch (err) { toast.error((err as Error).message); } finally { setBusy(false); }
  };
  return (
    <div className="mt-2 space-y-2 rounded-md border bg-card p-2">
      <div className="font-semibold">Completar aqui</div>
      <div className="flex flex-wrap items-end gap-2">
        {!v.sigfis_ug && (
          <FormField label="Código SIGFIS da unidade gestora" htmlFor="d260-ug"
            hint={v.sigfis_ug_sugerido?.codigo ? `Sugerido: ${v.sigfis_ug_sugerido.origem} — confira` : "Código da unidade no SIGFIS do TCE-RJ (não foi possível sugerir)"}>
            <Input id="d260-ug" className="h-8 w-28" inputMode="numeric" maxLength={4} value={f.sigfis_ug} onChange={(e) => set("sigfis_ug", e.target.value.replace(/\D/g, ""))} />
          </FormField>)}
        {!v.atual && v.opcoes.length > 0 && (
          <FormField label="Vínculo do servidor" htmlFor="d260-vinc">
            <Select id="d260-vinc" className="h-8" value={f.vinculo} onChange={(e) => set("vinculo", e.target.value)}>
              {v.opcoes.map((o) => <option key={o.id} value={o.id}>{o.rotulo}</option>)}
              <option value="">Incluir outro vínculo…</option>
            </Select>
          </FormField>)}
      </div>
      {novo && (
        <div className="flex flex-wrap items-end gap-2">
          <FormField label="Órgão" htmlFor="d260-org">
            <Select id="d260-org" className="h-8 w-72" value={f.orgao} onChange={(e) => set("orgao", e.target.value)}>
              <option value="">Escolha…</option>
              {v.orgaos.map((o) => <option key={o.id} value={o.id}>{o.nome}{o.sigfis ? ` (${o.sigfis})` : ""}</option>)}
            </Select>
          </FormField>
          <FormField label="Matrícula" htmlFor="d260-mat"><Input id="d260-mat" className="h-8 w-28" value={f.matricula} onChange={(e) => set("matricula", e.target.value)} /></FormField>
          <FormField label="Cargo" htmlFor="d260-cargo"><Input id="d260-cargo" className="h-8 w-48" value={f.cargo} onChange={(e) => set("cargo", e.target.value)} /></FormField>
          <FormField label="Admissão" htmlFor="d260-adm"><Input id="d260-adm" type="date" className="h-8 w-40" value={f.admissao} onChange={(e) => set("admissao", e.target.value)} /></FormField>
          <FormField label="Classe / nível" htmlFor="d260-niv"><Input id="d260-niv" className="h-8 w-32" value={f.nivel} onChange={(e) => set("nivel", e.target.value)} /></FormField>
        </div>)}
      {missOrganCode && (
        <FormField label="Código SIGFIS do órgão" htmlFor="d260-orgcod" hint="4 dígitos; fica gravado no cadastro do órgão">
          <Input id="d260-orgcod" className="h-8 w-28" inputMode="numeric" maxLength={4} value={f.sigfis_orgao} onChange={(e) => set("sigfis_orgao", e.target.value.replace(/\D/g, ""))} />
        </FormField>)}
      {novo && Object.values(v.sugestao).some(Boolean) && <p className="text-muted-foreground">Matrícula, cargo e admissão vieram da leitura do processo — confira.</p>}
      <Button size="sm" onClick={save} disabled={busy}>Gravar e conferir de novo</Button>
    </div>
  );
}


/** Salários de contribuição (SalContr.txt): planilha Excel/CSV da ficha financeira ou do histórico da origem. */
export function SalaryImport({ info, canEdit, onDone }: { info: Info; canEdit: boolean; onDone: () => void }) {
  const ref = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [erros, setErros] = useState<{ linha: number; mensagem: string }[]>([]);
  const send = async () => {
    const file = ref.current?.files?.[0];
    if (!file) return;
    setBusy(true);
    try {
      const fd = new FormData();
      fd.append("person", info.pessoa);
      fd.append("file", file);
      const res = await fetch("/api/backend/previdencia/salarios/import", { method: "POST", body: fd, credentials: "same-origin" });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail || body.file || "Falha na importação.");
      setErros(body.erros ?? []);
      toast.success(`${body.incluidos} competência(s) incluída(s), ${body.atualizados} atualizada(s)${body.erros?.length ? ` — ${body.erros.length} linha(s) com erro` : ""}.`);
      onDone();
    } catch (err) { toast.error((err as Error).message); } finally {
      setBusy(false);
      if (ref.current) ref.current.value = "";
    }
  };
  const modelo = () => download("previdencia/salarios/modelo", "modelo-salarios-contribuicao.xlsx").catch((e) => toast.error((e as Error).message));
  return (
    <div className="rounded-md border p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div><span className="font-semibold">Salários de contribuição (SalContr.txt)</span>{" "}
          <Badge variant={info.salarios ? "success" : "warning"}>{info.salarios} competência(s) cadastrada(s)</Badge></div>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="outline" onClick={modelo}><Download /> Modelo Excel</Button>
          {canEdit && <>
            <input ref={ref} type="file" accept=".xlsx,.csv,.txt" className="hidden" onChange={send} />
            <Button size="sm" onClick={() => ref.current?.click()} disabled={busy}>{busy ? <Loader2 className="animate-spin" /> : <FileUp />} Importar planilha</Button>
          </>}
        </div>
      </div>
      <p className="mt-1 text-muted-foreground">
        Preencha o modelo com a competência e o salário de contribuição de cada mês (desde 07/1994), tirados da ficha financeira
        ou do histórico de contribuições do órgão de origem, e importe. Competência repetida é atualizada. Ficha financeira em
        PDF com texto (não escaneado)? Importe em <Link className="text-primary underline" href="/ativos/ficha-financeira">Departamento Pessoal › Ficha financeira</Link>,
        marque a rubrica da base/contribuição e, na <Link className="text-primary underline" href={`/cadastros/pessoas/${info.pessoa}`}>Pasta do Servidor</Link> › Remuneração,
        use “Levar bases ao histórico contributivo”.
      </p>
      {erros.length > 0 && (
        <ul className="mt-1 ml-4 list-disc text-critical">{erros.slice(0, 8).map((e) => <li key={e.linha}>Linha {e.linha}: {e.mensagem}</li>)}
          {erros.length > 8 && <li>… e mais {erros.length - 8}</li>}</ul>)}
    </div>
  );
}


type Payslip = {
  documento: string; pagina: number; leitura: string; arquivo: string; competencia: string; total_proventos: string;
  base_previdencia: string; soma_rubricas: string; incompleto: boolean;
  rubricas: { codigo: string; descricao: string; valor: string; sugerido: boolean }[];
};
type PayRow = { usar: boolean; nome: string; valor: string; fundamentacao: string; correlacao: string };
const brl = (v: string) => Number(v || 0).toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** Última remuneração no cargo efetivo (UltRemun.txt): montada a partir do contracheque da época de atividade lido
 *  no processo — a equipe marca as parcelas permanentes, corrige o que o OCR leu errado e acrescenta o que faltou. */
export function LastPay({ id, info, canEdit, onDone }: { id: string; info: Info; canEdit: boolean; onDone: () => void }) {
  const [open, setOpen] = useState(false);
  const { data, error } = useSWR<{ contracheques: Payslip[] }>(open ? `concessoes/${id}/deliberacao260/ultima-remuneracao` : null, fetcher);
  const [sel, setSel] = useState<string>("");
  const [manual, setManual] = useState(false);
  const [comp, setComp] = useState("");
  const [rows, setRows] = useState<PayRow[]>([]);
  const [busy, setBusy] = useState(false);
  const cheques = data?.contracheques ?? [];
  const cur = cheques.find((c) => c.documento === sel);
  const num = (v: string) => Number(String(v || "0").includes(",") ? String(v).replace(/\./g, "").replace(",", ".") : v) || 0;
  const typeIn = () => {  // sem contracheque lido (ou para corrigir): a equipe digita as parcelas
    setSel("");
    setManual(true);
    setRows(info.ultima_remuneracao.length
      ? info.ultima_remuneracao.map((p) => ({ usar: true, nome: p.nome, valor: p.valor, fundamentacao: "", correlacao: "" }))
      : [{ usar: true, nome: "Vencimento", valor: "", fundamentacao: "", correlacao: "Vencimento" }]);
  };
  const pick = (c: Payslip) => {
    setManual(false);
    setSel(c.documento);
    const ref = c.competencia ? `Contracheque ${c.competencia.split("-").reverse().join("/")}` : `Contracheque fls. ${c.pagina}`;
    const lidas = c.rubricas.map((r) => ({ usar: r.sugerido, nome: (r.descricao || `Rubrica ${r.codigo}`).slice(0, 60), valor: r.valor,
      fundamentacao: ref, correlacao: "" }));
    setRows(lidas.length ? lidas : [{ usar: true, nome: "Vencimento", valor: "", fundamentacao: ref, correlacao: "Vencimento" }]);
  };
  const total = rows.filter((r) => r.usar).reduce((s, r) => s + num(r.valor), 0);
  const save = async () => {
    setBusy(true);
    try {
      await api(`concessoes/${id}/deliberacao260/ultima-remuneracao`, { method: "POST", body: {
        parcelas: rows.filter((r) => r.usar).map(({ nome, valor, fundamentacao, correlacao }) => ({ nome, valor, fundamentacao, correlacao })),
        origem: cur ? `contracheque da atividade, fls. ${cur.pagina} do processo` : "digitada pela equipe",
        competencia: cur?.competencia || comp } });
      toast.success("Última remuneração gravada: o UltRemun.txt já sai no ZIP.");
      setOpen(false);
      onDone();
    } catch (err) { toast.error((err as Error).message); } finally { setBusy(false); }
  };
  const setRow = (i: number, k: keyof PayRow, v: string | boolean) => setRows((rs) => rs.map((r, j) => (j === i ? { ...r, [k]: v } : r)));
  return (
    <div className="rounded-md border p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div><span className="font-semibold">Última remuneração na atividade (UltRemun.txt)</span>{" "}
          {info.ultima_remuneracao.length
            ? <Badge variant="success">{info.ultima_remuneracao.length} parcela(s) · R$ {brl(String(info.ultima_remuneracao.reduce((s, p) => s + Number(p.valor), 0)))}</Badge>
            : <Badge variant="warning">não informada</Badge>}</div>
        {canEdit && <Button size="sm" variant={info.ultima_remuneracao.length ? "outline" : "default"} onClick={() => setOpen((v) => !v)}>
          {open ? "Fechar" : info.ultima_remuneracao.length ? "Corrigir" : "Informar a última remuneração"}</Button>}
      </div>
      {info.ultima_remuneracao.length > 0 && !open && (
        <p className="mt-1 text-muted-foreground">{info.ultima_remuneracao.map((p) => `${p.nome} R$ ${brl(p.valor)}`).join(" · ")}</p>)}
      {open && (
        <div className="mt-2 space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            {!data && !error && <span className="flex items-center gap-1 text-muted-foreground"><Loader2 className="h-3.5 w-3.5 animate-spin" /> procurando contracheques lidos…</span>}
            {error && <span className="text-warning">Não foi possível buscar os contracheques lidos: digite as parcelas.</span>}
            {data && cheques.length === 0 && <span className="text-muted-foreground">Nenhum contracheque da época de atividade foi lido neste processo.</span>}
            {cheques.map((c) => (
              <Button key={c.documento} size="sm" variant={sel === c.documento ? "default" : "outline"} onClick={() => pick(c)}>
                Usar contracheque {c.competencia ? c.competencia.split("-").reverse().join("/") : "(competência não lida)"} · fls. {c.pagina}{c.total_proventos ? ` · R$ ${brl(c.total_proventos)}` : ""}
              </Button>))}
            <Button size="sm" variant={manual ? "default" : "outline"} onClick={typeIn}>Digitar as parcelas</Button>
          </div>
          {(() => {
            if (!cur && !manual) return null;
            return (
                <>
                  {manual && (
                    <FormField label="Competência da última remuneração (mês/ano, antes da inativação)" htmlFor="ur-comp">
                      <Input id="ur-comp" type="month" className="h-8 w-48" value={comp} onChange={(e) => setComp(e.target.value)} />
                    </FormField>)}
                  {cur && cur.rubricas.length === 0 && <p className="rounded border border-warning bg-warning-soft/40 p-1.5">O leitor não conseguiu ler as rubricas deste contracheque (fls. {cur.pagina}): digite as parcelas olhando a página.</p>}
                  {cur?.incompleto && <p className="rounded border border-warning bg-warning-soft/40 p-1.5">⚠ As rubricas lidas somam R$ {brl(cur.soma_rubricas)}, mas o total de proventos do contracheque é R$ {brl(cur.total_proventos)}: o OCR não leu alguma linha. Confira a página {cur.pagina} e inclua o que faltou (ou escolha outro contracheque).</p>}
                  <Table>
                    <TableHeader><TableRow><TableHead className="w-12">Usar</TableHead><TableHead>Parcela</TableHead><TableHead>Fundamentação</TableHead><TableHead>Correlação</TableHead><TableHead className="text-right">Valor (R$)</TableHead><TableHead className="w-10" /></TableRow></TableHeader>
                    <TableBody>
                      {rows.map((r, i) => (
                        <TableRow key={i} className={r.usar ? "" : "opacity-50"}>
                          <TableCell><input type="checkbox" checked={r.usar} onChange={(e) => setRow(i, "usar", e.target.checked)} /></TableCell>
                          <TableCell><Input className="h-7" value={r.nome} maxLength={60} onChange={(e) => setRow(i, "nome", e.target.value)} /></TableCell>
                          <TableCell><Input className="h-7" value={r.fundamentacao} maxLength={100} onChange={(e) => setRow(i, "fundamentacao", e.target.value)} /></TableCell>
                          <TableCell><Input className="h-7 w-28" value={r.correlacao} maxLength={40} placeholder="ex.: Vencimento" onChange={(e) => setRow(i, "correlacao", e.target.value)} /></TableCell>
                          <TableCell><Input className="ml-auto h-7 w-28 text-right" inputMode="decimal" value={r.valor} onChange={(e) => setRow(i, "valor", e.target.value)} /></TableCell>
                          <TableCell><Button size="icon" variant="ghost" onClick={() => setRows((rs) => rs.filter((_, j) => j !== i))}><Trash2 /></Button></TableCell>
                        </TableRow>))}
                    </TableBody>
                  </Table>
                  <div className="flex flex-wrap items-center gap-3">
                    <Button size="sm" variant="ghost" onClick={() => setRows((rs) => [...rs, { usar: true, nome: "", valor: "", fundamentacao: rows[0]?.fundamentacao ?? "", correlacao: "" }])}><Plus /> Incluir parcela</Button>
                    <span>Total marcado: <b>R$ {brl(String(total))}</b>{cur?.base_previdencia && <> · base previdenciária do contracheque: <b>R$ {brl(cur.base_previdencia)}</b>
                      {Math.abs(total - Number(cur.base_previdencia)) < 0.005 ? <span className="text-success"> ✓ confere</span> : <span className="text-warning"> (diferente — confira)</span>}</>}</span>
                    <Button size="sm" onClick={save} disabled={busy || !rows.some((r) => r.usar)}>{busy ? <Loader2 className="animate-spin" /> : null} Gravar última remuneração</Button>
                  </div>
                  <p className="text-muted-foreground">Desmarque o que é eventual (1/3 de férias, 13º, diferenças, horas extras). Valores como 1.234,56. Fundamentação e verba de correlação são obrigatórias no FATIMA.</p>
              </>
            );
          })()}
        </div>)}
    </div>
  );
}
