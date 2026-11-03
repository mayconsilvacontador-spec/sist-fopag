"use client";

/** Abono aniversário dos aposentados e pensionistas: regra da lei do ente + concessão a pedido, com processo. */
import { useState } from "react";
import useSWR from "swr";
import { toast } from "sonner";
import { Gift, Save } from "lucide-react";

import { useSession } from "@/components/providers/session-provider";
import { ErrorState, LoadingRows } from "@/components/shared/data-states";
import { FormField } from "@/components/shared/form-field";
import { PageHeader } from "@/components/shared/page-header";
import { ProcessPicker } from "@/components/shared/process-picker";
import { RequirePermission } from "@/components/shared/require-permission";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogBody, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input, Select } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { api, fetcher, qs } from "@/lib/api";
import { formatCurrency } from "@/lib/format";

const MONTHS = ["Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho", "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro"];
type Cfg = { valor: string; rubrica: string; publico: string[]; lei: string } | null;
type Row = { beneficio: string; nome: string; tipo: string; folha: string; matricula: string; aniversario: string; competencia: string; concedido: boolean; competencia_paga: string; processo: string; valor: string };

export function BirthdayBonusPage() {
  return <RequirePermission module="folha.diferencas"><BirthdayBonus /></RequirePermission>;
}

function BirthdayBonus() {
  const { can } = useSession();
  const now = new Date();
  const [ano, setAno] = useState(now.getFullYear());
  const [mes, setMes] = useState(now.getMonth() + 1);
  const { data, error, isLoading, mutate } = useSWR<{ configuracao: Cfg; linhas: Row[] }>(`folha/abono-aniversario${qs({ ano, mes })}`, fetcher);
  const [granting, setGranting] = useState<Row | null>(null);
  const cfg = data?.configuracao;
  return (
    <>
      <PageHeader title="Abono aniversário" description="Concedido a pedido do aposentado ou pensionista, com processo no Protocolo: o valor entra na folha do mês do aniversário, uma vez por ano."
        breadcrumb={[{ label: "Folha de Pagamento" }, { label: "Aposentados e pensionistas" }, { label: "Abono aniversário" }]} />
      {error && <ErrorState error={error} />}
      <div className="grid gap-4 xl:grid-cols-12">
        <Card className="xl:col-span-4">
          <CardHeader><CardTitle>Regra do abono (lei do ente)</CardTitle></CardHeader>
          <CardContent>{data && <ConfigForm cfg={cfg ?? null} editable={can("folha.diferencas", "editar")} onSaved={() => mutate()} />}</CardContent>
        </Card>
        <Card className="xl:col-span-8">
          <div className="flex flex-wrap items-end gap-2 border-b px-4 py-2.5">
            <FormField label="Aniversariantes de" className="w-40">
              <Select value={mes} onChange={(e) => setMes(Number(e.target.value))}>{MONTHS.map((m, i) => <option key={m} value={i + 1}>{m}</option>)}</Select>
            </FormField>
            <FormField label="Ano" className="w-24"><Input type="number" value={ano} onChange={(e) => setAno(Number(e.target.value))} /></FormField>
            <span className="pb-2 text-xs text-muted-foreground">{data ? `${data.linhas.length} beneficiário(s) · ${data.linhas.filter((r) => r.concedido).length} concedido(s)` : ""}</span>
          </div>
          <Table>
            <TableHeader><TableRow><TableHead>Beneficiário</TableHead><TableHead>Aniversário</TableHead><TableHead>Folha</TableHead><TableHead>Situação</TableHead><TableHead className="w-28" /></TableRow></TableHeader>
            <TableBody>
              {isLoading && !data && <LoadingRows cols={5} />}
              {data?.linhas.map((r) => (
                <TableRow key={r.beneficio}>
                  <TableCell><div className="font-medium">{r.nome}</div><div className="text-2xs text-muted-foreground">{r.tipo} · mat. {r.matricula || "—"}</div></TableCell>
                  <TableCell>{r.aniversario}</TableCell>
                  <TableCell className="text-xs">{r.folha}</TableCell>
                  <TableCell>{r.concedido
                    ? <><Badge variant="success">Concedido</Badge><div className="text-2xs text-muted-foreground">folha {r.competencia_paga} · {formatCurrency(r.valor)} · processo {r.processo}</div></>
                    : <Badge variant="neutral">Não requerido</Badge>}</TableCell>
                  <TableCell>{!r.concedido && cfg && can("folha.diferencas", "incluir") && <Button size="sm" variant="outline" onClick={() => setGranting(r)}><Gift /> Conceder</Button>}</TableCell>
                </TableRow>
              ))}
              {data && data.linhas.length === 0 && <TableRow><TableCell colSpan={5} className="py-6 text-center text-sm text-muted-foreground">Nenhum beneficiário ativo faz aniversário neste mês.</TableCell></TableRow>}
            </TableBody>
          </Table>
        </Card>
      </div>
      {granting && <GrantDialog row={granting} ano={ano} cfg={cfg!} onClose={() => setGranting(null)} onDone={() => mutate()} />}
    </>
  );
}

function ConfigForm({ cfg, editable, onSaved }: { cfg: Cfg; editable: boolean; onSaved: () => void }) {
  const [f, setF] = useState({ valor: cfg?.valor?.replace(".", ",") ?? "", lei: cfg?.lei ?? "", rubrica: cfg?.rubrica ?? "0060",
    vigencia: `${new Date().getFullYear()}-01`, apos: cfg ? cfg.publico.includes("APOSENTADORIA") : true, pens: cfg ? cfg.publico.includes("PENSAO") : true });
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    try {
      await api("folha/abono-aniversario/configurar", { method: "POST", body: { valor: f.valor, lei: f.lei, rubrica: f.rubrica, vigencia: f.vigencia,
        publico: [f.apos && "APOSENTADORIA", f.pens && "PENSAO"].filter(Boolean) } });
      toast.success("Regra do abono salva."); onSaved();
    } catch (e) { toast.error((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <div className="space-y-3 text-xs">
      {!cfg && <p className="rounded border border-warning-border bg-warning-soft p-2">Ainda não configurado: informe o valor e a lei para poder conceder.</p>}
      <FormField label="Valor (R$)"><Input inputMode="decimal" value={f.valor} placeholder="300,00" disabled={!editable} onChange={(e) => setF({ ...f, valor: e.target.value })} /></FormField>
      <FormField label="Lei que institui"><Input value={f.lei} placeholder="Lei Municipal nº ..." disabled={!editable} onChange={(e) => setF({ ...f, lei: e.target.value })} /></FormField>
      <FormField label="Rubrica" hint="Criada como provento com IRRF, sem contribuição e sem 13º — confira com a lei em Rubricas dos benefícios.">
        <Input value={f.rubrica} disabled={!editable} onChange={(e) => setF({ ...f, rubrica: e.target.value })} /></FormField>
      <div className="flex gap-4">
        <label className="flex items-center gap-1.5"><input type="checkbox" checked={f.apos} disabled={!editable} onChange={(e) => setF({ ...f, apos: e.target.checked })} /> Aposentados</label>
        <label className="flex items-center gap-1.5"><input type="checkbox" checked={f.pens} disabled={!editable} onChange={(e) => setF({ ...f, pens: e.target.checked })} /> Pensionistas</label>
      </div>
      {editable && <>
        <FormField label="Vale a partir de"><Input type="month" value={f.vigencia} onChange={(e) => setF({ ...f, vigencia: e.target.value })} /></FormField>
        <Button size="sm" onClick={save} disabled={busy}><Save /> {cfg ? "Salvar nova vigência" : "Salvar"}</Button>
      </>}
    </div>
  );
}

function GrantDialog({ row, ano, cfg, onClose, onDone }: { row: Row; ano: number; cfg: NonNullable<Cfg>; onClose: () => void; onDone: () => void }) {
  const [processo, setProcesso] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const go = async () => {
    setBusy(true);
    try {
      const r = await api<{ competencia: string; em_atraso: boolean }>("folha/abono-aniversario/conceder", { method: "POST", body: { beneficio: row.beneficio, processo, ano } });
      toast.success(`Abono lançado na folha de ${r.competencia}${r.em_atraso ? " (o mês do aniversário já estava fechado)" : ""}.`);
      onDone(); onClose();
    } catch (e) { toast.error((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <Dialog open onOpenChange={(v) => !v && onClose()}>
      <DialogContent size="md">
        <DialogHeader><DialogTitle>Conceder abono aniversário {ano}</DialogTitle>
          <DialogDescription>{row.nome} · aniversário {row.aniversario} · {formatCurrency(cfg.valor)} ({cfg.lei})</DialogDescription></DialogHeader>
        <DialogBody className="space-y-3 text-xs">
          <FormField label="Processo do Protocolo com o requerimento" required><ProcessPicker value={processo} onChange={setProcesso} /></FormField>
          <p className="text-muted-foreground">O valor entra uma única vez na folha de {row.competencia} (ou na próxima aberta, se essa já estiver fechada).</p>
          <div className="flex justify-end gap-2"><Button variant="outline" onClick={onClose}>Cancelar</Button><Button onClick={go} disabled={busy || !processo}><Gift /> Conceder</Button></div>
        </DialogBody>
      </DialogContent>
    </Dialog>
  );
}
