"use client";

/** Folha paralela dos benefícios: cada beneficiário no SIST × contracheque do sistema anterior. */
import { Fragment, useRef, useState } from "react";
import useSWR from "swr";
import { toast } from "sonner";
import { CheckCircle2, Download, Loader2, Upload } from "lucide-react";

import { useSession } from "@/components/providers/session-provider";
import { ErrorState, LoadingRows } from "@/components/shared/data-states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { download, fetcher } from "@/lib/api";
import { formatCurrency } from "@/lib/format";
import type { PayrollRun } from "@/lib/types";

type Totals = Record<"proventos" | "descontos" | "liquido" | "contribuicao" | "irrf", string>;
type Row = { beneficiario: string; matricula: string; situacao: "OK" | "DIVERGE" | "SEM_ANTERIOR"; sist: Totals; anterior: Totals | null; diferencas: Partial<Totals>;
  rubricas_anterior: { codigo: string; rubrica: string; natureza: string; valor: string }[] };
type Conf = { competencia: string; conferidos: number; iguais: number; com_diferenca: number; sem_anterior: number; liquido_sist: string; liquido_anterior: string;
  so_no_anterior: { beneficiario: string; matricula: string; liquido_anterior: string }[]; linhas: Row[] };
const COLS: [keyof Totals, string][] = [["proventos", "Proventos"], ["descontos", "Descontos"], ["contribuicao", "Contribuição"], ["irrf", "IRRF"], ["liquido", "Líquido"]];

export function LegacyComparison({ run }: { run: PayrollRun }) {
  const { can } = useSession();
  const { data, error, mutate } = useSWR<Conf>(`folha/folhas/${run.id}/conferencia-anterior`, fetcher);
  const ref = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [check, setCheck] = useState<{ total_erros: number; erros: { linha: number; mensagem: string }[]; gravado: boolean } | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const send = async (confirmar: boolean) => {
    const file = ref.current?.files?.[0];
    if (!file) { toast.error("Selecione a planilha do sistema anterior."); return; }
    setBusy(true);
    try {
      const fd = new FormData();
      fd.append("file", file);
      if (confirmar) fd.append("confirmar", "1");
      const r = await fetch("/api/backend/folha/folhas/importar-anterior", { method: "POST", body: fd, credentials: "same-origin" });
      const body = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(body.detail || "Falha na importação.");
      setCheck(body);
      if (body.gravado) { toast.success("Contracheques do sistema anterior gravados."); mutate(); }
    } catch (e) { toast.error((e as Error).message); } finally { setBusy(false); }
  };
  if (error) return <ErrorState error={error} />;
  return (
    <div className="space-y-3">
      {can("folha.conferencia", "aprovar") && (
        <Card className="space-y-2 p-3 text-xs">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-medium">Contracheques do sistema anterior ({data?.competencia}):</span>
            <Button size="sm" variant="ghost" onClick={() => download("folha/folhas/modelo-anterior", "SIST_contracheques_sistema_anterior.xlsx").catch((e) => toast.error((e as Error).message))}><Download /> Modelo</Button>
            <input ref={ref} type="file" accept=".xlsx,.csv" className="text-xs" onChange={() => setCheck(null)} />
            <Button size="sm" variant="outline" onClick={() => send(false)} disabled={busy}>{busy ? <Loader2 className="animate-spin" /> : <CheckCircle2 />} Conferir arquivo</Button>
            {check && !check.gravado && check.total_erros === 0 && <Button size="sm" onClick={() => send(true)} disabled={busy}><Upload /> Gravar</Button>}
          </div>
          {check && check.total_erros > 0 && <ul className="max-h-32 overflow-y-auto rounded border p-2 thin-scroll">{check.erros.map((e, i) => <li key={i}>Linha {e.linha}: {e.mensagem}</li>)}</ul>}
          <p className="text-muted-foreground">Mesmo leiaute da ficha financeira (CPF, competência, rubrica, P/D, valor). Os códigos dos dois sistemas são diferentes: a conferência é pelos totais, pela contribuição e pelo IRRF de cada beneficiário.</p>
        </Card>
      )}
      {data && (
        <div className="flex flex-wrap gap-2 text-xs">
          <Badge variant="success">{data.iguais} igual(is)</Badge>
          <Badge variant={data.com_diferenca ? "critical" : "neutral"}>{data.com_diferenca} com diferença</Badge>
          <Badge variant={data.sem_anterior ? "warning" : "neutral"}>{data.sem_anterior} sem contracheque antigo</Badge>
          <Badge variant={data.so_no_anterior.length ? "critical" : "neutral"}>{data.so_no_anterior.length} só no sistema anterior</Badge>
          <span className="text-muted-foreground">Líquido SIST {formatCurrency(data.liquido_sist)} × anterior {formatCurrency(data.liquido_anterior)}</span>
        </div>
      )}
      {data && data.so_no_anterior.length > 0 && (
        <Card className="border-critical/40 p-3 text-xs">
          <div className="mb-1 font-medium text-critical">Pagos pelo sistema anterior e fora desta folha do SIST (confira se faltou implantar):</div>
          {data.so_no_anterior.map((r) => <div key={r.beneficiario + r.matricula}>{r.beneficiario} · mat. {r.matricula || "—"} · líquido {formatCurrency(r.liquido_anterior)}</div>)}
        </Card>
      )}
      <Card>
        <Table>
          <TableHeader><TableRow><TableHead>Beneficiário</TableHead>{COLS.map(([, l]) => <TableHead key={l} className="text-right">{l} SIST / anterior</TableHead>)}<TableHead>Situação</TableHead></TableRow></TableHeader>
          <TableBody>
            {!data && <LoadingRows cols={7} />}
            {data?.linhas.map((r) => (
              <Fragment key={r.beneficiario + r.matricula}>
                <TableRow className="cursor-pointer" onClick={() => setOpen(open === r.beneficiario ? null : r.beneficiario)}>
                  <TableCell className="font-medium">{r.beneficiario}<div className="text-2xs text-muted-foreground">mat. {r.matricula || "—"}</div></TableCell>
                  {COLS.map(([k]) => (
                    <TableCell key={k} className={`text-right tabular text-xs ${r.diferencas[k] ? "font-semibold text-critical" : ""}`}>
                      {formatCurrency(r.sist[k])}<div className="text-muted-foreground">{r.anterior ? formatCurrency(r.anterior[k]) : "—"}</div>
                    </TableCell>))}
                  <TableCell>{r.situacao === "OK" ? <Badge variant="success">Igual</Badge> : r.situacao === "DIVERGE" ? <Badge variant="critical">Diferença</Badge> : <Badge variant="warning">Sem antigo</Badge>}</TableCell>
                </TableRow>
                {open === r.beneficiario && r.rubricas_anterior.length > 0 && (
                  <TableRow><TableCell colSpan={7} className="bg-muted/30 text-2xs">
                    Sistema anterior: {r.rubricas_anterior.map((x) => `${x.codigo} ${x.rubrica} (${x.natureza === "PROVENTO" ? "P" : x.natureza === "DESCONTO" ? "D" : "B"}) ${formatCurrency(x.valor)}`).join(" · ")}
                  </TableCell></TableRow>
                )}
              </Fragment>
            ))}
          </TableBody>
        </Table>
      </Card>
    </div>
  );
}
