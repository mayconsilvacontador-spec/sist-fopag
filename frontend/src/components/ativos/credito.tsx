"use client";

/** Relação de crédito da Folha de Ativos (o arquivo do banco é gerado em Gestão Financeira › Pagamentos). */
import Link from "next/link";
import useSWR from "swr";
import { Download } from "lucide-react";

import { downloadCsv } from "@/components/folha/run-detail";
import { useSession } from "@/components/providers/session-provider";
import { ErrorState, LoadingRows } from "@/components/shared/data-states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { fetcher } from "@/lib/api";
import { formatCPF, formatCurrency } from "@/lib/format";

type Row = { banco: string; banco_nome: string; agencia: string; conta: string; tipo: string; cpf: string; nome: string; matricula: string; liquido: string };

export function ActiveCreditCard({ id, label, status }: { id: string; label: string; status: string }) {
  const { can } = useSession();
  const allowed = can("ativos.folha", "exportar");
  const { data, error } = useSWR<Row[]>(allowed ? `ativos/folhas/${id}/credito` : null, fetcher);
  if (!allowed) return null;
  if (error) return <ErrorState error={error} />;
  const byBank = new Map<string, { nome: string; qtd: number; total: number }>();
  data?.forEach((r) => {
    const k = r.banco || "—";
    const cur = byBank.get(k) ?? { nome: r.banco_nome || "Sem conta bancária", qtd: 0, total: 0 };
    cur.qtd += 1;
    cur.total += Number(r.liquido);
    byBank.set(k, cur);
  });
  return (
    <Card className="mt-4">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b px-4 py-2 text-xs">
        <div>
          <div className="text-sm font-semibold">Relação de crédito</div>
          <span className="text-muted-foreground">
            {status === "PAGA" ? "Folha paga." : status === "FECHADA"
              ? <>Folha fechada: gere o lote e o arquivo do banco (CNAB 240) em <Link className="text-primary underline" href="/financeiro/pagamentos">Gestão Financeira › Pagamentos</Link>, com a conta do órgão.</>
              : "Prévia — o lote de pagamento só sai depois de a folha ser fechada."}
          </span>
        </div>
        <Button size="sm" variant="outline" disabled={!data}
          onClick={() => data && downloadCsv(`credito-ativos-${label}.csv`, ["Banco", "Agência", "Conta", "Tipo", "CPF", "Matrícula", "Nome", "Líquido"],
            data.map((r) => [r.banco, r.agencia, r.conta, r.tipo, formatCPF(r.cpf), r.matricula, r.nome, r.liquido.replace(".", ",")]))}><Download /> Planilha</Button>
      </div>
      <div className="flex flex-wrap gap-2 border-b px-4 py-2">
        {[...byBank.entries()].map(([k, v]) => (
          <Badge key={k} variant={k === "—" ? "warning" : "neutral"}>{k} {v.nome}: {v.qtd} · {formatCurrency(v.total)}</Badge>
        ))}
      </div>
      <div className="max-h-96 overflow-y-auto thin-scroll">
        <Table>
          <TableHeader><TableRow><TableHead>Banco</TableHead><TableHead>Agência</TableHead><TableHead>Conta</TableHead><TableHead>Servidor</TableHead><TableHead className="text-right">Líquido</TableHead></TableRow></TableHeader>
          <TableBody>
            {!data && <LoadingRows cols={5} />}
            {data?.map((r, i) => (
              <TableRow key={i}>
                <TableCell>{r.banco || <span className="text-warning">sem conta</span>}</TableCell><TableCell>{r.agencia}</TableCell><TableCell>{r.conta}</TableCell>
                <TableCell>{r.nome} <span className="text-2xs text-muted-foreground">({r.matricula})</span></TableCell>
                <TableCell className="text-right tabular">{formatCurrency(r.liquido)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </Card>
  );
}
