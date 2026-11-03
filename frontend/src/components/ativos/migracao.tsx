"use client";

/** Migração da folha de ativos de outro sistema: modelo Excel com abas, conferido antes de gravar. */
import { useRef, useState } from "react";
import Link from "next/link";
import { toast } from "sonner";
import { CheckCircle2, Download, FileSpreadsheet, Loader2, Upload } from "lucide-react";

import { useSession } from "@/components/providers/session-provider";
import { PageHeader } from "@/components/shared/page-header";
import { RequirePermission } from "@/components/shared/require-permission";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { download } from "@/lib/api";

type Resultado = {
  abas: Record<string, { linhas: number; gravadas: number; atualizadas: number; erros: number }>;
  erros: { aba: string; linha: number | string; mensagem: string }[]; avisos: { aba: string; linha: number | string; mensagem: string }[];
  total_erros: number; gravado: boolean; mensagem?: string;
};

const PASSOS: [string, string][] = [
  ["RUBRICAS", "Todas as rubricas, com o MESMO código do sistema anterior e a regra: valor fixo ou %, sobre o vencimento ou sobre a base do RPPS, proporcional aos dias ou cheio, centavos arredondados ou truncados."],
  ["TABELA_VENCIMENTOS", "Vencimento de cada cargo/nível com VIGÊNCIA, desde o mês mais antigo que será calculado. Sem ela, meses antigos usam o vencimento atual (o erro mais comum)."],
  ["SERVIDORES", "Cadastro e vínculo (mesmas colunas da tabela padrão de servidores)."],
  ["LANCAMENTOS", "O que cada servidor recebe ou desconta todo mês (ex.: ADI 15%, abono R$ 50, plano de saúde 9,1% da base), com competência inicial e final."],
];

export function MigrationPage() {
  return <RequirePermission module="ativos.migracao"><Migration /></RequirePermission>;
}

function Migration() {
  const { can } = useSession();
  const ref = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<Resultado | null>(null);

  const send = async (confirmar: boolean) => {
    const file = ref.current?.files?.[0];
    if (!file) { toast.error("Selecione o modelo preenchido."); return; }
    setBusy(true);
    try {
      const fd = new FormData();
      fd.append("file", file);
      if (confirmar) fd.append("confirmar", "1");
      const r = await fetch("/api/backend/ativos/migracao/importar", { method: "POST", body: fd, credentials: "same-origin" });
      const body = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(body.detail || "Falha na importação.");
      setRes(body);
      if (body.gravado) toast.success("Migração gravada. Calcule a folha e confira com o sistema anterior.");
      else if (confirmar) toast.error(body.mensagem || "Nada foi gravado.");
    } catch (err) {
      toast.error((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <PageHeader title="Migração de servidores (outro sistema)"
        description="Traga servidores, rubricas, tabela de vencimentos e lançamentos de outro sistema de folha para o SIST calcular igual, centavo por centavo."
        breadcrumb={[{ label: "Departamento Pessoal" }, { label: "Migração de servidores" }]} />
      <div className="grid gap-4 xl:grid-cols-12">
        <Card className="xl:col-span-7">
          <CardContent className="space-y-3 p-5 text-sm">
            <div className="flex flex-wrap items-center gap-2">
              <FileSpreadsheet className="h-5 w-5 text-primary" />
              <span className="font-semibold">1. Baixe o modelo e preencha as abas</span>
              <div className="flex-1" />
              <Button variant="outline" size="sm" onClick={() => download("ativos/migracao/modelo", "SIST_modelo_migracao_folha_ativos.xlsx").catch((e) => toast.error((e as Error).message))}>
                <Download /> Modelo de migração
              </Button>
            </div>
            <ol className="space-y-1.5 text-xs">
              {PASSOS.map(([aba, txt]) => <li key={aba}><b className="font-mono">{aba}</b> — {txt}</li>)}
            </ol>
            <div className="border-t pt-3">
              <div className="mb-2 font-semibold">2. Envie o modelo: o sistema confere tudo antes de gravar</div>
              <div className="flex flex-wrap items-center gap-2">
                <input ref={ref} type="file" accept=".xlsx" className="text-xs" onChange={() => setRes(null)} />
                <Button size="sm" variant="outline" onClick={() => send(false)} disabled={busy}>
                  {busy ? <Loader2 className="animate-spin" /> : <CheckCircle2 />} Conferir
                </Button>
                {res && !res.gravado && res.total_erros === 0 && can("ativos.migracao", "incluir") && (
                  <Button size="sm" onClick={() => send(true)} disabled={busy}><Upload /> Gravar migração</Button>
                )}
              </div>
            </div>
            {res && (
              <div className="space-y-2 text-xs">
                <Badge variant={res.gravado ? "success" : res.total_erros ? "critical" : "info"}>
                  {res.gravado ? "Gravado" : res.total_erros ? `${res.total_erros} linha(s) com erro — nada será gravado` : "Conferência sem erros (nada gravado ainda)"}
                </Badge>
                <Table>
                  <TableHeader><TableRow><TableHead>Aba</TableHead><TableHead className="text-right">Linhas</TableHead><TableHead className="text-right">Novas</TableHead><TableHead className="text-right">Atualizadas</TableHead><TableHead className="text-right">Erros</TableHead></TableRow></TableHeader>
                  <TableBody>
                    {Object.entries(res.abas).map(([aba, a]) => (
                      <TableRow key={aba}><TableCell className="font-mono">{aba}</TableCell><TableCell className="text-right">{a.linhas}</TableCell>
                        <TableCell className="text-right">{a.gravadas}</TableCell><TableCell className="text-right">{a.atualizadas}</TableCell>
                        <TableCell className={a.erros ? "text-right font-semibold text-critical" : "text-right"}>{a.erros}</TableCell></TableRow>
                    ))}
                  </TableBody>
                </Table>
                {res.erros.length > 0 && (
                  <ul className="max-h-48 overflow-y-auto rounded border bg-card p-2 thin-scroll">
                    {res.erros.map((e, i) => <li key={i}><b>{e.aba}</b> linha {e.linha}: {e.mensagem}</li>)}
                  </ul>
                )}
                {res.avisos.length > 0 && (
                  <ul className="max-h-32 overflow-y-auto rounded border bg-warning-soft/40 p-2 thin-scroll">
                    {res.avisos.map((e, i) => <li key={i}><b>{e.aba}</b> linha {e.linha}: {e.mensagem}</li>)}
                  </ul>
                )}
              </div>
            )}
          </CardContent>
        </Card>
        <Card className="xl:col-span-5">
          <CardContent className="space-y-2 p-5 text-xs">
            <div className="text-sm font-semibold">3. Prova real (folha paralela)</div>
            <p>Para ter a garantia de que o cálculo está certo, faça a folha em paralelo com o sistema anterior:</p>
            <ol className="list-decimal space-y-1 pl-4">
              <li>Importe a <Link className="text-primary underline" href="/ativos/ficha-financeira">ficha financeira</Link> do sistema anterior (Excel ou PDF da ficha anual).</li>
              <li>Abra e calcule a <Link className="text-primary underline" href="/ativos/folhas">folha do órgão</Link> no mesmo mês.</li>
              <li>Na folha, clique em <b>Conferência com o sistema anterior</b>: cada servidor é comparado rubrica por rubrica.</li>
              <li>Diferença? A tela diz qual rubrica. Ajuste a regra (Rubricas), o valor (Tabela de vencimentos) ou o lançamento e recalcule.</li>
              <li>Repita até zerar e faça alguns meses diferentes (admissão no meio do mês, reajuste, adicional por tempo, férias).</li>
            </ol>
            <p className="text-muted-foreground">Dica para descobrir a regra de uma rubrica na ficha antiga: valor que cai pela metade no mês de admissão
              no dia 16 é proporcional; desconto que despreza a 3ª casa (111,7765 → 111,77) é truncado; desconto igual a x% de
              vencimento + vantagens é % da base do RPPS.</p>
          </CardContent>
        </Card>
      </div>
    </>
  );
}
