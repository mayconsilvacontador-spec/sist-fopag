"use client";

/** As 9 abas do processo de folha. Calcular/conferir/fechar chamam os endpoints de sempre da folha (mesmo motor). */
import Link from "next/link";
import { useRef, useState } from "react";
import useSWR from "swr";
import { toast } from "sonner";
import { CheckCircle2, Circle, Download, FileText, Layers, Loader2, Plus, Trash2, Upload } from "lucide-react";

import { useSession } from "@/components/providers/session-provider";
import { ErrorState } from "@/components/shared/data-states";
import { FormField } from "@/components/shared/form-field";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog, DialogBody, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input, Select, Textarea } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api, download, fetcher } from "@/lib/api";
import { formatCurrency, formatDate, formatDateTime } from "@/lib/format";

import { SupplementDialog, situationVariant, type Options, type Summary } from "./processos";

type Rec = { id: string; tipo: string; tipo_display: string; numero: string; data: string | null; valor: string | null; fundo: string; descricao: string; anexo: string; sha256: string; por: string; em: string; ativo: boolean; motivo_cancelamento: string; resolvida_em: string | null };
type Detail = Summary & {
  folha: null | { id: string; tipo: "ATIVOS" | "BENEFICIOS"; status: string; status_display: string; kind: string; kind_display: string; rotulo: string; avisos: string[]; totais: Record<string, string | number>; suplementar: Record<string, string>; conferida_por: string; fechada_por: string };
  versoes: { numero: number; hash: string; em: string; por: string; liquido: string; beneficiarios: number }[]; versao_atual: number | null;
  atestos: { id: string; tipo_display: string; versao: number; por: string; em: string; observacao: string; invalidado_em: string | null; motivo_invalidacao: string }[];
  aprovacao: { por: string; em: string } | null;
  checklist: { chave: string; rotulo: string; marcado: { por: string; em: string } | null }[];
  registros: Rec[];
  pagamento: { lotes: { id: string; numero: number; situacao: string; total: string; itens: number; data: string }[]; rejeitados: { beneficiario: string; valor: string; mensagem: string }[]; pendentes: number; pagos: number; por_retorno: number; comprovado: boolean };
  encargos: { chave: string; nome: string; tipo_registro: string; apurado: string; registrado: string; diferenca: string }[];
  encerramento: { item: string; ok: boolean; detalhe: string; bloqueia: boolean }[];
  concluido: { por: string; em: string } | null;
  demonstrativos: { tipo: string; nome: string }[];
  movimentos: null | { anterior: string; incluidos: { nome: string; matricula: string; liquido: string }[]; excluidos: { nome: string; matricula: string; liquido: string }[]; alterados: { nome: string; matricula: string; anterior: string; liquido: string }[] };
  rubricas: { tipo: string; codigo: string; nome: string; qtde: number; valor: string }[];
  anexos: { id: string; descricao: string; arquivo: string; sha256: string; em: string }[];
  andamentos: { tipo: string; texto: string; de: string; para: string; em: string; por: string }[];
  principal: Summary | null; suplementares: Summary[];
  linhas: { linhas: { id: string; beneficiario: string; matricula: string; rubrica: string; rubrica_nome: string; natureza: string; valor: string; referencia: string; descricao: string; lancado_por: string }[];
    diferencas: { id: string; beneficiario: string; origem: string; total: string; periodo: string; nesta_folha: boolean; processo: string }[] };
  pode_editar: boolean;
};

const act = async (fn: () => Promise<unknown>, ok: string, done: () => void) => {
  try { await fn(); toast.success(ok); done(); } catch (e) { toast.error((e as Error).message); }
};

function Totals({ d }: { d: Detail }) {
  const items: [string, string][] = [["Beneficiários", String(d.beneficiarios ?? 0)], ["Proventos", formatCurrency(d.proventos)], ["Descontos", formatCurrency(d.descontos)], ["Líquido", formatCurrency(d.liquido)]];
  return <div className="grid gap-2 sm:grid-cols-4">{items.map(([k, v]) => <Card key={k} className="p-3"><div className="text-2xs text-muted-foreground">{k}</div><div className="text-sm font-semibold tabular-nums">{v}</div></Card>)}</div>;
}

/** Painel do processo do tipo Folha de Pagamento, na própria tela do processo do Protocolo. `tramitacao` = dados, andamentos e anexos do Protocolo. */
export function PayrollProcessDetail({ id, tramitacao, onChanged }: { id: string; tramitacao: React.ReactNode; onChanged: () => void }) {
  const { data: d, error, mutate } = useSWR<Detail>(`folha/processos/${id}`, fetcher);
  const { data: opts } = useSWR<Options>("folha/processos/opcoes", fetcher);
  const [tab, setTab] = useState("dados");
  if (error) return <ErrorState error={error} />;
  if (!d) return <Loader2 className="animate-spin" />;
  const refresh = () => { mutate(); onChanged(); };
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <Badge variant={situationVariant(d.situacao)}>{d.situacao_display}</Badge>
        <span className="font-medium">{d.modalidade_display}{d.sequencia && d.folha?.kind === "SUPLEMENTAR" ? ` nº ${d.sequencia}` : ""} — {d.competencia} — {d.categoria_display} — {d.onde}</span>
      </div>
      <Totals d={d} />
      <Tabs value={tab} onValueChange={setTab}>
        <TabsList className="flex-wrap">
          {[["dados", "1. Dados gerais"], ["demonstrativos", "2. Demonstrativos"], ["conferencia", "3. Conferência"], ["orcamento", "4. Execução orçamentária"], ["liquidacao", "5. Liquidação"], ["pagamento", "6. Autorização e pagamento"], ["encargos", "7. Encargos e consignações"], ["tramitacao", "8. Tramitação"], ["encerramento", "9. Encerramento"]]
            .map(([k, v]) => <TabsTrigger key={k} value={k}>{v}</TabsTrigger>)}
        </TabsList>
        <TabsContent value="dados"><General d={d} opts={opts} refresh={refresh} /></TabsContent>
        <TabsContent value="demonstrativos"><Statements d={d} /></TabsContent>
        <TabsContent value="conferencia"><Conference d={d} refresh={refresh} /></TabsContent>
        <TabsContent value="orcamento"><Records d={d} refresh={refresh} kinds={[["EMPENHO", "Empenho"]]} help="Empenhos feitos no sistema contábil: registre o número, o valor e anexe o documento." /></TabsContent>
        <TabsContent value="liquidacao"><Records d={d} refresh={refresh} kinds={[["LIQUIDACAO", "Liquidação"]]} help="Documentos comprobatórios, atestos e registros externos de liquidação." /></TabsContent>
        <TabsContent value="pagamento"><Payment d={d} refresh={refresh} /></TabsContent>
        <TabsContent value="encargos"><Charges d={d} refresh={refresh} /></TabsContent>
        <TabsContent value="tramitacao">{tramitacao}</TabsContent>
        <TabsContent value="encerramento"><Closing d={d} refresh={refresh} /></TabsContent>
      </Tabs>
    </div>
  );
}

/** Calcular → conferir → aprovar → fechar: a mesma folha das telas de sempre. */
function RunActions({ d, refresh }: { d: Detail; refresh: () => void }) {
  const [busy, setBusy] = useState("");
  const [approve, setApprove] = useState(false);
  const f = d.folha;
  if (!f) return <p className="text-xs text-muted-foreground">A folha foi excluída. Abra outro processo para gerar a folha desta competência.</p>;
  const ativos = f.tipo === "ATIVOS";
  const base = ativos ? `ativos/folhas/${f.id}` : `folha/folhas/${f.id}`;
  const run = async (key: string, path: string, ok: string) => {
    setBusy(key);
    await act(() => api(`${base}/${path}`, { method: "POST" }), ok, refresh);
    setBusy("");
  };
  const screen = ativos ? `/ativos/folhas/${f.id}` : `/folha/folha-mensal/${f.id}`;
  return (
    <div className="flex flex-wrap items-center gap-2">
      {["ABERTA", "CALCULADA", "CONFERIDA"].includes(f.status) && <Button size="sm" disabled={!!busy} onClick={() => run("calc", ativos ? "calcular" : "calculate", "Folha calculada.")}>{busy === "calc" && <Loader2 className="animate-spin" />} {f.status === "ABERTA" ? "Calcular folha" : "Recalcular"}</Button>}
      {f.status === "CALCULADA" && <Button size="sm" variant="outline" disabled={!!busy} onClick={() => run("check", ativos ? "conferir" : "check", "Conferência atestada.")}>Atestar conferência</Button>}
      {f.status === "CONFERIDA" && !d.aprovacao && <Button size="sm" variant="outline" onClick={() => setApprove(true)}>Aprovar</Button>}
      {f.status === "CONFERIDA" && d.aprovacao && <Button size="sm" variant="outline" disabled={!!busy} onClick={() => run("close", ativos ? "fechar" : "close", "Fechada para pagamento; demonstrativos anexados.")}>Fechar para pagamento</Button>}
      <Button size="sm" variant="ghost" asChild><Link href={screen}>Abrir a folha completa</Link></Button>
      {approve && <PasswordDialog title="Aprovar a folha" description="Fica registrado quem aprovou e os valores desta versão. Se recalcular, a aprovação cai." action="Aprovar" extra="observacao" onClose={() => setApprove(false)}
        onConfirm={(password, observacao) => act(() => api(`folha/processos/${d.id}/aprovar`, { method: "POST", body: { password, observacao } }), "Folha aprovada.", () => { setApprove(false); refresh(); })} />}
    </div>
  );
}

function PasswordDialog({ title, description, action, extra, extraLabel, needText, onClose, onConfirm, children }: { title: string; description: string; action: string; extra?: string; extraLabel?: string; needText?: boolean; onClose: () => void; onConfirm: (password: string, text: string) => void; children?: React.ReactNode }) {
  const [password, setPassword] = useState("");
  const [text, setText] = useState("");
  return (
    <Dialog open onOpenChange={(v) => !v && onClose()}>
      <DialogContent size="md">
        <DialogHeader><DialogTitle>{title}</DialogTitle><DialogDescription>{description}</DialogDescription></DialogHeader>
        <DialogBody className="space-y-3">
          {children}
          {extra && <FormField label={extraLabel ?? "Observação"} required={needText}><Textarea value={text} onChange={(e) => setText(e.target.value)} /></FormField>}
          <FormField label="Sua senha" required><Input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} /></FormField>
          <div className="flex justify-end gap-2"><Button variant="outline" onClick={onClose}>Cancelar</Button><Button disabled={!password || (needText && text.trim().length < 10)} onClick={() => onConfirm(password, text)}>{action}</Button></div>
        </DialogBody>
      </DialogContent>
    </Dialog>
  );
}

function General({ d, opts, refresh }: { d: Detail; opts?: Options; refresh: () => void }) {
  const { can } = useSession();
  const [sup, setSup] = useState(false);
  const s = d.folha?.suplementar ?? {};
  const isSup = d.folha?.kind === "SUPLEMENTAR";
  const rows: [string, string][] = [["Folha", d.folha?.rotulo ?? "—"], ["Situação da folha", d.folha?.status_display ?? "—"], ["Fundo / fonte", d.fundo || "—"], ["Setor atual", d.setor], ["Conferida por", d.folha?.conferida_por || "—"], ["Aprovada por", d.aprovacao?.por || "—"], ["Fechada por", d.folha?.fechada_por || "—"]];
  return (
    <div className="space-y-3">
      <Card className="space-y-3 p-3 text-xs">
        <RunActions d={d} refresh={refresh} />
        <div className="grid gap-x-6 gap-y-1 sm:grid-cols-2">{rows.map(([k, v]) => <div key={k} className="flex justify-between gap-2 border-b py-1"><span className="text-muted-foreground">{k}</span><span className="text-right font-medium">{v}</span></div>)}</div>
      </Card>
      {isSup && (
        <Card className="space-y-1 p-3 text-xs">
          <p className="font-medium">Suplementar: {s.tipo_display}</p>
          <p>Referência: {s.referencia_de} a {s.referencia_ate}</p><p>Motivo: {s.motivo}</p><p>Fundamento: {s.fundamento}</p><p>Documento: {s.documento}</p>
        </Card>
      )}
      {isSup && <SupplementLines d={d} opts={opts} refresh={refresh} />}
      <Card className="space-y-2 p-3 text-xs">
        <div className="flex items-center justify-between">
          <span className="font-medium">Folhas relacionadas</span>
          {!isSup && can("ativos.processos_folha", "incluir") && opts && <Button size="sm" variant="outline" onClick={() => setSup(true)}><Layers /> Abrir suplementar desta folha</Button>}
        </div>
        {d.principal && <p>Folha principal: <Link className="text-primary underline" href={`/protocolo/processos/${d.principal.processo_id}`}>{d.principal.processo} — {d.principal.modalidade_display} {d.principal.competencia}</Link></p>}
        {d.suplementares.map((x) => <p key={x.id}>Suplementar nº {x.sequencia}: <Link className="text-primary underline" href={`/protocolo/processos/${x.processo_id}`}>{x.processo}</Link> — {formatCurrency(x.liquido)} — {x.situacao_display}</p>)}
        {!d.principal && !d.suplementares.length && <p className="text-muted-foreground">Nenhuma.</p>}
      </Card>
      {sup && opts && <SupplementDialog opts={opts} principal={d} onClose={() => setSup(false)} />}
    </div>
  );
}

function SupplementLines({ d, opts, refresh }: { d: Detail; opts?: Options; refresh: () => void }) {
  const editable = d.pode_editar && ["ABERTA", "CALCULADA", "CONFERIDA"].includes(d.folha?.status ?? "");
  const [q, setQ] = useState("");
  const { data: people } = useSWR<{ id: string; nome: string; matricula: string }[]>(editable ? `folha/processos/${d.id}/beneficiarios?q=${encodeURIComponent(q)}` : null, fetcher);
  const rubricas = (d.folha?.tipo === "ATIVOS" ? opts?.rubricas_ativos : opts?.rubricas_beneficios) ?? [];
  const [form, setForm] = useState({ beneficiario: "", rubrica: "", valor: "", referencia: d.folha?.suplementar?.referencia_ate ?? "", descricao: "", justificativa: "" });
  const [dup, setDup] = useState(false);
  const set = (k: keyof typeof form, v: string) => setForm((f) => ({ ...f, [k]: v }));
  const add = async () => {
    try {
      await api(`folha/processos/${d.id}/linhas`, { method: "POST", body: form });
      toast.success("Lançamento incluído. Calcule a suplementar.");
      setForm((f) => ({ ...f, valor: "", descricao: "", justificativa: "" })); setDup(false); refresh();
    } catch (e) { const m = (e as Error).message; toast.error(m); if (m.includes("justifique")) setDup(true); }
  };
  const remove = (id: string) => {
    const justificativa = window.prompt("Por que retirar este lançamento? (mínimo de 10 caracteres)");
    if (justificativa) act(() => api(`folha/processos/${d.id}/linhas/${id}/remover`, { method: "POST", body: { justificativa } }), "Lançamento retirado.", refresh);
  };
  return (
    <Card className="space-y-3 p-3 text-xs">
      <p className="font-medium">Beneficiários contemplados</p>
      {editable && (
        <div className="grid items-end gap-2 sm:grid-cols-6">
          <FormField label="Buscar" className="sm:col-span-1"><Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Nome ou matrícula" /></FormField>
          <FormField label="Beneficiário" className="sm:col-span-2"><Select value={form.beneficiario} onChange={(e) => set("beneficiario", e.target.value)}><option value="">Selecione...</option>{people?.map((p) => <option key={p.id} value={p.id}>{p.nome} ({p.matricula})</option>)}</Select></FormField>
          <FormField label="Rubrica" className="sm:col-span-1"><Select value={form.rubrica} onChange={(e) => set("rubrica", e.target.value)}><option value="">Selecione...</option>{rubricas.map((r) => <option key={r.codigo} value={r.codigo}>{r.codigo} — {r.nome}</option>)}</Select></FormField>
          <FormField label="Valor"><Input value={form.valor} onChange={(e) => set("valor", e.target.value)} placeholder="0,00" /></FormField>
          <FormField label="Ref. (MM/AAAA)"><Input value={form.referencia} onChange={(e) => set("referencia", e.target.value)} /></FormField>
          <FormField label="Descrição" className="sm:col-span-3"><Input value={form.descricao} onChange={(e) => set("descricao", e.target.value)} /></FormField>
          {dup && <FormField label="Justificativa da repetição" required className="sm:col-span-2"><Input value={form.justificativa} onChange={(e) => set("justificativa", e.target.value)} /></FormField>}
          <Button size="sm" disabled={!form.beneficiario || !form.rubrica || !form.valor} onClick={add}><Plus /> Incluir</Button>
        </div>
      )}
      <Table>
        <TableHeader><TableRow><TableHead>Beneficiário</TableHead><TableHead>Rubrica</TableHead><TableHead>Referência</TableHead><TableHead className="text-right">Valor</TableHead><TableHead>Lançado por</TableHead><TableHead /></TableRow></TableHeader>
        <TableBody>
          {d.linhas.linhas.map((l) => (
            <TableRow key={l.id}><TableCell>{l.beneficiario} <span className="text-muted-foreground">({l.matricula})</span>{l.descricao && <div className="text-2xs text-muted-foreground">{l.descricao}</div>}</TableCell>
              <TableCell>{l.rubrica} — {l.rubrica_nome}</TableCell><TableCell>{l.referencia}</TableCell><TableCell className="text-right tabular-nums">{formatCurrency(l.valor)}</TableCell><TableCell>{l.lancado_por}</TableCell>
              <TableCell>{editable && <Button size="icon" variant="ghost" className="h-7 w-7" aria-label="Retirar" onClick={() => remove(l.id)}><Trash2 className="text-destructive" /></Button>}</TableCell></TableRow>))}
          {!d.linhas.linhas.length && <TableRow><TableCell colSpan={6} className="text-muted-foreground">Nenhum lançamento.</TableCell></TableRow>}
        </TableBody>
      </Table>
      {d.linhas.diferencas.length > 0 && (
        <div className="space-y-1">
          <p className="font-medium">Diferenças apuradas (decisão judicial, TCE, revisão)</p>
          {d.linhas.diferencas.map((x) => (
            <div key={x.id} className="flex flex-wrap items-center justify-between gap-2 border-b py-1">
              <span>{x.beneficiario} — {x.origem} — {x.periodo} {x.processo && `— proc. ${x.processo}`} — <b>{formatCurrency(x.total)}</b></span>
              {editable && <Button size="sm" variant={x.nesta_folha ? "ghost" : "outline"} onClick={() => act(() => api(`folha/processos/${d.id}/diferenca`, { method: "POST", body: { diferenca: x.id, incluir: !x.nesta_folha } }), x.nesta_folha ? "Retirada desta folha." : "Incluída nesta folha.", refresh)}>{x.nesta_folha ? "Retirar" : "Incluir nesta folha"}</Button>}
            </div>))}
        </div>
      )}
    </Card>
  );
}

function Statements({ d }: { d: Detail }) {
  const ok = d.folha && d.folha.status !== "ABERTA";
  const m = d.movimentos;
  return (
    <div className="space-y-3">
      <Card className="space-y-2 p-3 text-xs">
        <p className="font-medium">Demonstrativos em PDF{d.versao_atual ? ` (versão ${d.versao_atual} do cálculo)` : ""}</p>
        {!ok && <p className="text-muted-foreground">Calcule a folha para emitir.</p>}
        {ok && <div className="flex flex-wrap gap-2">{d.demonstrativos.map((x) => <Button key={x.tipo} size="sm" variant="outline" onClick={() => download(`folha/processos/${d.id}/demonstrativo/${x.tipo}`, `${x.tipo}.pdf`).catch((e) => toast.error((e as Error).message))}><Download /> {x.nome}</Button>)}</div>}
        <p className="text-muted-foreground">Ao fechar a folha, todos entram sozinhos nos documentos do processo, com hash.</p>
      </Card>
      {d.rubricas.length > 0 && (
        <Card className="p-3 text-xs">
          <p className="mb-2 font-medium">Demonstrativo por rubrica</p>
          <Table><TableHeader><TableRow><TableHead>Código</TableHead><TableHead>Rubrica</TableHead><TableHead>Tipo</TableHead><TableHead className="text-right">Qtde.</TableHead><TableHead className="text-right">Valor</TableHead></TableRow></TableHeader>
            <TableBody>{d.rubricas.map((r) => <TableRow key={`${r.tipo}${r.codigo}${r.nome}`}><TableCell>{r.codigo}</TableCell><TableCell>{r.nome}</TableCell><TableCell>{r.tipo}</TableCell><TableCell className="text-right">{r.qtde}</TableCell><TableCell className="text-right tabular-nums">{formatCurrency(r.valor)}</TableCell></TableRow>)}</TableBody></Table>
        </Card>
      )}
      {m && (
        <Card className="space-y-1 p-3 text-xs">
          <p className="font-medium">Movimentações{m.anterior ? ` em relação a ${m.anterior}` : ""}</p>
          <p>{m.incluidos.length} incluído(s){m.incluidos.length ? `: ${m.incluidos.map((x) => x.nome).slice(0, 8).join(", ")}` : ""}</p>
          <p>{m.excluidos.length} excluído(s){m.excluidos.length ? `: ${m.excluidos.map((x) => x.nome).slice(0, 8).join(", ")}` : ""}</p>
          <p>{m.alterados.length} com valor alterado</p>
        </Card>
      )}
      <Card className="p-3 text-xs">
        <p className="mb-2 font-medium">Histórico de cálculos</p>
        <Table><TableHeader><TableRow><TableHead>Versão</TableHead><TableHead>Calculada em</TableHead><TableHead>Por</TableHead><TableHead className="text-right">Beneficiários</TableHead><TableHead className="text-right">Líquido</TableHead><TableHead>Hash</TableHead></TableRow></TableHeader>
          <TableBody>{d.versoes.map((v) => <TableRow key={v.numero}><TableCell>{v.numero}</TableCell><TableCell>{formatDateTime(v.em)}</TableCell><TableCell>{v.por}</TableCell><TableCell className="text-right">{v.beneficiarios}</TableCell><TableCell className="text-right tabular-nums">{formatCurrency(v.liquido)}</TableCell><TableCell className="font-mono text-2xs">{v.hash.slice(0, 12)}</TableCell></TableRow>)}
            {!d.versoes.length && <TableRow><TableCell colSpan={6} className="text-muted-foreground">Ainda não calculada.</TableCell></TableRow>}</TableBody></Table>
      </Card>
    </div>
  );
}

function Conference({ d, refresh }: { d: Detail; refresh: () => void }) {
  const canTick = d.folha?.status === "CALCULADA" && d.pode_editar;
  return (
    <div className="space-y-3">
      <Card className="space-y-2 p-3 text-xs">
        <RunActions d={d} refresh={refresh} />
        <p className="font-medium">Checklist (obrigatório para atestar a conferência)</p>
        {d.checklist.map((c) => (
          <button key={c.chave} type="button" disabled={!canTick} className="flex w-full items-center gap-2 text-left disabled:opacity-70"
            onClick={() => act(() => api(`folha/processos/${d.id}/checklist`, { method: "POST", body: { chave: c.chave, marcado: !c.marcado } }), "Checklist atualizado.", refresh)}>
            {c.marcado ? <CheckCircle2 className="h-4 w-4 text-success" /> : <Circle className="h-4 w-4 text-muted-foreground" />}
            <span>{c.rotulo}</span>{c.marcado && <span className="text-2xs text-muted-foreground">{c.marcado.por}</span>}
          </button>))}
      </Card>
      {(d.folha?.avisos.length ?? 0) > 0 && <Card className="p-3 text-xs"><p className="mb-1 font-medium">Avisos do cálculo</p><ul className="list-disc pl-4">{d.folha?.avisos.map((a) => <li key={a}>{a}</li>)}</ul></Card>}
      <Records d={d} refresh={refresh} kinds={[["INCONSISTENCIA", "Inconsistência"], ["PARECER", "Parecer"]]} help="Aponte inconsistências e pareceres. Inconsistência em aberto impede atestar. Corrija o dado na origem (cadastro ou lançamento) e recalcule." noFile />
      <Card className="p-3 text-xs">
        <p className="mb-2 font-medium">Atestos</p>
        {d.atestos.map((a) => <div key={a.id} className={a.invalidado_em ? "border-b py-1 text-muted-foreground line-through decoration-1" : "border-b py-1"}>{a.tipo_display} (versão {a.versao}) — {a.por} — {formatDateTime(a.em)}{a.invalidado_em && <span className="ml-1 no-underline">invalidado: {a.motivo_invalidacao}</span>}</div>)}
        {!d.atestos.length && <p className="text-muted-foreground">Nenhum atesto ainda.</p>}
      </Card>
    </div>
  );
}

function Records({ d, refresh, kinds, help, noFile = false }: { d: Detail; refresh: () => void; kinds: [string, string][]; help: string; noFile?: boolean }) {
  const [tipo, setTipo] = useState(kinds[0][0]);
  const [numero, setNumero] = useState("");
  const [data, setData] = useState("");
  const [valor, setValor] = useState("");
  const [descricao, setDescricao] = useState("");
  const [busy, setBusy] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  const rows = d.registros.filter((r) => kinds.some(([k]) => k === r.tipo));
  const send = async () => {
    setBusy(true);
    try {
      const fd = new FormData();
      Object.entries({ tipo, numero, data, valor, descricao }).forEach(([k, v]) => v && fd.append(k, v));
      const f = file.current?.files?.[0];
      if (f) fd.append("file", f);
      const r = await fetch(`/api/backend/folha/processos/${d.id}/registros/`, { method: "POST", body: fd, credentials: "same-origin" });
      const body = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(body.detail || "Falha ao registrar.");
      toast.success("Registrado no processo.");
      setNumero(""); setValor(""); setDescricao(""); if (file.current) file.current.value = "";
      refresh();
    } catch (e) { toast.error((e as Error).message); } finally { setBusy(false); }
  };
  const cancel = (id: string) => {
    const justificativa = window.prompt("Por que cancelar este registro? (mínimo de 10 caracteres)");
    if (justificativa) act(() => api(`folha/processos/${d.id}/registros/${id}/cancelar`, { method: "POST", body: { justificativa } }), "Registro cancelado.", refresh);
  };
  const resolve = (id: string) => {
    const texto = window.prompt("Como foi resolvida?");
    if (texto) act(() => api(`folha/processos/${d.id}/registros/${id}/resolver`, { method: "POST", body: { texto } }), "Inconsistência resolvida.", refresh);
  };
  return (
    <Card className="space-y-3 p-3 text-xs">
      <p className="text-muted-foreground">{help}</p>
      {d.pode_editar && (
        <div className="grid items-end gap-2 sm:grid-cols-6">
          {kinds.length > 1 && <FormField label="Tipo"><Select value={tipo} onChange={(e) => setTipo(e.target.value)}>{kinds.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select></FormField>}
          {!noFile && <FormField label="Número"><Input value={numero} onChange={(e) => setNumero(e.target.value)} /></FormField>}
          {!noFile && <FormField label="Data"><Input type="date" value={data} onChange={(e) => setData(e.target.value)} /></FormField>}
          {!noFile && <FormField label="Valor"><Input value={valor} onChange={(e) => setValor(e.target.value)} placeholder="0,00" /></FormField>}
          <FormField label="Descrição" className={noFile ? "sm:col-span-4" : ""}><Input value={descricao} onChange={(e) => setDescricao(e.target.value)} /></FormField>
          {!noFile && <FormField label="Documento" required><input ref={file} type="file" accept=".pdf,.jpg,.jpeg,.png" className="w-full text-xs" /></FormField>}
          <Button size="sm" disabled={busy} onClick={send}>{busy ? <Loader2 className="animate-spin" /> : <Upload />} Registrar</Button>
        </div>
      )}
      <Table>
        <TableHeader><TableRow><TableHead>Tipo</TableHead><TableHead>Número / data</TableHead><TableHead className="text-right">Valor</TableHead><TableHead>Descrição</TableHead><TableHead>Documento</TableHead><TableHead>Por</TableHead><TableHead /></TableRow></TableHeader>
        <TableBody>
          {rows.map((r) => (
            <TableRow key={r.id} className={r.ativo ? "" : "text-muted-foreground line-through decoration-1"}>
              <TableCell>{r.tipo_display}{r.resolvida_em && <Badge variant="success" className="ml-1">resolvida</Badge>}</TableCell>
              <TableCell>{r.numero} {r.data ? formatDate(r.data) : ""}</TableCell>
              <TableCell className="text-right tabular-nums">{r.valor ? formatCurrency(r.valor) : ""}</TableCell>
              <TableCell className="whitespace-pre-line">{r.descricao}{!r.ativo && <div className="no-underline">cancelado: {r.motivo_cancelamento}</div>}</TableCell>
              <TableCell>{r.anexo && <span className="inline-flex items-center gap-1"><FileText className="h-3 w-3" />{r.anexo}</span>}</TableCell>
              <TableCell>{r.por}</TableCell>
              <TableCell className="whitespace-nowrap">
                {r.ativo && d.pode_editar && r.tipo === "INCONSISTENCIA" && !r.resolvida_em && <Button size="sm" variant="ghost" onClick={() => resolve(r.id)}>Resolver</Button>}
                {r.ativo && d.pode_editar && <Button size="icon" variant="ghost" className="h-7 w-7" aria-label="Cancelar registro" onClick={() => cancel(r.id)}><Trash2 className="text-destructive" /></Button>}
              </TableCell>
            </TableRow>))}
          {!rows.length && <TableRow><TableCell colSpan={7} className="text-muted-foreground">Nenhum registro.</TableCell></TableRow>}
        </TableBody>
      </Table>
    </Card>
  );
}

function Payment({ d, refresh }: { d: Detail; refresh: () => void }) {
  const p = d.pagamento;
  const [ext, setExt] = useState(false);
  const [when, setWhen] = useState("");
  return (
    <div className="space-y-3">
      <Card className="space-y-2 p-3 text-xs">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="font-medium">Lotes bancários</p>
          <div className="flex gap-2">
            <Button size="sm" variant="outline" asChild><Link href="/financeiro/pagamentos">Gestão Financeira › Pagamentos</Link></Button>
            {d.folha?.status === "FECHADA" && !p.lotes.length && <Button size="sm" variant="outline" onClick={() => setExt(true)}>Pagamento feito fora do sistema</Button>}
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          <Badge variant={p.comprovado ? "success" : "warning"}>{p.comprovado ? "Pagamento comprovado" : "Pagamento ainda não comprovado"}</Badge>
          <Badge variant="neutral">{p.pagos} pago(s)</Badge><Badge variant="neutral">{p.pendentes} aguardando</Badge><Badge variant={p.rejeitados.length ? "critical" : "neutral"}>{p.rejeitados.length} rejeitado(s)</Badge>
        </div>
        <p className="text-muted-foreground">A remessa ao banco não comprova pagamento: vale o retorno do banco ou o comprovante anexado.</p>
        {p.lotes.map((b) => <div key={b.id} className="border-b py-1">Lote {b.numero} — {b.situacao} — {b.itens} crédito(s) — {formatCurrency(b.total)} — {formatDate(b.data)}</div>)}
        {p.rejeitados.length > 0 && <div><p className="font-medium text-critical">Créditos rejeitados</p>{p.rejeitados.map((r) => <div key={r.beneficiario}>{r.beneficiario} — {formatCurrency(r.valor)} — {r.mensagem}</div>)}</div>}
      </Card>
      <Records d={d} refresh={refresh} kinds={[["AUTORIZACAO", "Autorização de pagamento"], ["ORDEM_PAGAMENTO", "Ordem de pagamento"], ["COMPROVANTE_PAGAMENTO", "Comprovante de pagamento"]]} help="Autorizações, ordens e comprovantes de pagamento." />
      {ext && (
        <PasswordDialog title="Pagamento feito fora do sistema" description="Só vale se os comprovantes anexados somarem exatamente o líquido da folha." action="Confirmar pagamento" onClose={() => setExt(false)}
          onConfirm={(password) => act(() => api(`folha/processos/${d.id}/pagamento-externo`, { method: "POST", body: { password, data: when } }), "Pagamento comprovado.", () => { setExt(false); refresh(); })}>
          <FormField label="Data do pagamento" required><Input type="date" value={when} onChange={(e) => setWhen(e.target.value)} /></FormField>
        </PasswordDialog>
      )}
    </div>
  );
}

function Charges({ d, refresh }: { d: Detail; refresh: () => void }) {
  return (
    <div className="space-y-3">
      <Card className="p-3 text-xs">
        <Table><TableHeader><TableRow><TableHead>Encargo</TableHead><TableHead className="text-right">Apurado na folha</TableHead><TableHead className="text-right">Registrado</TableHead><TableHead className="text-right">Falta</TableHead></TableRow></TableHeader>
          <TableBody>{d.encargos.map((c) => <TableRow key={c.chave}><TableCell>{c.nome}</TableCell><TableCell className="text-right tabular-nums">{formatCurrency(c.apurado)}</TableCell><TableCell className="text-right tabular-nums">{c.registrado ? formatCurrency(c.registrado) : "—"}</TableCell><TableCell className="text-right tabular-nums">{c.diferenca ? formatCurrency(c.diferenca) : "—"}</TableCell></TableRow>)}</TableBody></Table>
      </Card>
      <Records d={d} refresh={refresh} kinds={[["RECOLHIMENTO_PREVIDENCIA", "Recolhimento previdenciário"], ["RECOLHIMENTO_IRRF", "Recolhimento do IRRF"], ["REPASSE_CONSIGNACAO", "Repasse de consignações"], ["OUTRO", "Outro documento"]]} help="Recolhimentos, retenções e repasses com o comprovante." />
    </div>
  );
}

function Closing({ d, refresh }: { d: Detail; refresh: () => void }) {
  const [open, setOpen] = useState(false);
  const pending = d.encerramento.filter((c) => c.bloqueia && !c.ok).length;
  return (
    <Card className="space-y-2 p-3 text-xs">
      {d.concluido && <Badge variant="success">Concluído por {d.concluido.por} em {formatDateTime(d.concluido.em)}</Badge>}
      {d.encerramento.map((c) => (
        <div key={c.item} className="flex items-start gap-2 border-b py-1">
          {c.ok ? <CheckCircle2 className="h-4 w-4 shrink-0 text-success" /> : <Circle className={c.bloqueia ? "h-4 w-4 shrink-0 text-critical" : "h-4 w-4 shrink-0 text-warning"} />}
          <span>{c.item}{c.detalhe && <span className="text-muted-foreground"> — {c.detalhe}</span>}{!c.bloqueia && !c.ok && <span className="text-warning"> (aviso)</span>}</span>
        </div>))}
      {!d.concluido && <div className="flex items-center justify-between pt-2"><span className="text-muted-foreground">{pending ? `${pending} pendência(s) impedem o encerramento.` : "Sem pendências que impeçam o encerramento."}</span><Button size="sm" disabled={pending > 0} onClick={() => setOpen(true)}>Encerrar processo</Button></div>}
      {open && <PasswordDialog title="Encerrar o processo" description="Gera o relatório final e conclui o processo no Protocolo. Depois disso, correção só por folha suplementar." action="Encerrar" extra="despacho" extraLabel="Despacho final" needText onClose={() => setOpen(false)}
        onConfirm={(password, despacho) => act(() => api(`folha/processos/${d.id}/encerrar`, { method: "POST", body: { password, despacho } }), "Processo concluído.", () => { setOpen(false); refresh(); })} />}
    </Card>
  );
}
