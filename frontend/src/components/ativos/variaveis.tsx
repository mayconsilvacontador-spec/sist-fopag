"use client";

/** Planilha das variáveis do mês da Folha de Ativos: baixa o modelo, confere e grava (tudo ou nada). */
import { useRef, useState } from "react";
import { toast } from "sonner";
import { CheckCircle2, Download, Loader2, Upload } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogBody, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input, Select } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { download } from "@/lib/api";

const MONTHS = ["Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho", "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro"];

type Msg = { linha: number; mensagem: string };
type Resultado = {
  linhas: number; lancamentos: number; faltas: number; ferias: number; ignoradas: number; competencia: string; gravado: boolean; mensagem?: string;
  erros: Msg[]; avisos: Msg[]; itens: { linha: number; matricula: string; nome: string; rubrica: string; valor: string; ate?: string }[];
};

export function VariablesDialog({ open, onClose, onDone }: { open: boolean; onClose: () => void; onDone: () => void }) {
  const now = new Date();
  const ref = useRef<HTMLInputElement>(null);
  const [mes, setMes] = useState(now.getMonth() + 1);
  const [ano, setAno] = useState(now.getFullYear());
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<Resultado | null>(null);

  const send = async (confirmar: boolean) => {
    const file = ref.current?.files?.[0];
    if (!file) { toast.error("Selecione a planilha preenchida."); return; }
    setBusy(true);
    try {
      const fd = new FormData();
      fd.append("file", file);
      fd.append("ano", String(ano));
      fd.append("mes", String(mes));
      if (confirmar) fd.append("confirmar", "1");
      const r = await fetch("/api/backend/ativos/lancamentos/importar-variaveis", { method: "POST", body: fd, credentials: "same-origin" });
      const body = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(body.detail || "Falha na importação.");
      setRes(body);
      if (body.gravado) { toast.success(`Variáveis de ${body.competencia} gravadas.`); onDone(); }
      else if (confirmar) toast.error(body.mensagem || "Nada foi gravado.");
    } catch (err) {
      toast.error((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={(v) => { if (!v) { setRes(null); onClose(); } }}>
      <DialogContent className="max-w-3xl">
        <DialogHeader><DialogTitle>Planilha de variáveis do mês</DialogTitle></DialogHeader>
        <DialogBody className="space-y-3 text-sm">
          <p className="text-xs text-muted-foreground">
            Tudo o que muda no mês (horas extras, gratificações eventuais, descontos avulsos ou parcelados, faltas, férias) numa planilha só.
            O sistema confere cada linha antes de gravar; enviar a mesma planilha de novo não duplica nada.
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="outline" size="sm" onClick={() => download("ativos/lancamentos/modelo-variaveis", "SIST_variaveis_do_mes.xlsx").catch((e) => toast.error((e as Error).message))}>
              <Download /> Baixar modelo (com a lista de servidores e rubricas)
            </Button>
          </div>
          <div className="flex flex-wrap items-end gap-2 border-t pt-3">
            <label className="text-xs">Competência
              <div className="mt-1 flex gap-1">
                <Select value={mes} onChange={(e) => { setMes(Number(e.target.value)); setRes(null); }} className="w-36">
                  {MONTHS.map((m, i) => <option key={m} value={i + 1}>{m}</option>)}
                </Select>
                <Input type="number" className="w-24" value={ano} onChange={(e) => { setAno(Number(e.target.value)); setRes(null); }} />
              </div>
            </label>
            <input ref={ref} type="file" accept=".xlsx" className="text-xs" onChange={() => setRes(null)} />
            <Button size="sm" variant="outline" onClick={() => send(false)} disabled={busy}>
              {busy ? <Loader2 className="animate-spin" /> : <CheckCircle2 />} Conferir
            </Button>
            {res && !res.gravado && res.erros.length === 0 && (
              <Button size="sm" onClick={() => send(true)} disabled={busy}><Upload /> Gravar variáveis</Button>
            )}
          </div>
          {res && (
            <div className="space-y-2 text-xs">
              <Badge variant={res.gravado ? "success" : res.erros.length ? "critical" : "info"}>
                {res.gravado ? "Gravado" : res.erros.length ? `${res.erros.length} linha(s) com erro — nada será gravado` : "Conferência sem erros (nada gravado ainda)"}
              </Badge>
              <div>{res.linhas} linha(s) · {res.lancamentos} lançamento(s) · {res.faltas} registro(s) de faltas · {res.ferias} de férias · {res.ignoradas} já lançada(s) — competência {res.competencia}</div>
              {res.erros.length > 0 && (
                <ul className="max-h-40 overflow-y-auto rounded border bg-card p-2 thin-scroll">
                  {res.erros.map((e, i) => <li key={i}>Linha {e.linha}: {e.mensagem}</li>)}
                </ul>
              )}
              {res.avisos.length > 0 && (
                <ul className="max-h-28 overflow-y-auto rounded border bg-warning-soft/40 p-2 thin-scroll">
                  {res.avisos.map((e, i) => <li key={i}>Linha {e.linha}: {e.mensagem}</li>)}
                </ul>
              )}
              {res.itens.length > 0 && (
                <div className="max-h-64 overflow-y-auto rounded border thin-scroll">
                  <Table>
                    <TableHeader><TableRow><TableHead>Linha</TableHead><TableHead>Servidor</TableHead><TableHead>Rubrica</TableHead><TableHead className="text-right">Valor</TableHead><TableHead>Até</TableHead></TableRow></TableHeader>
                    <TableBody>
                      {res.itens.map((it) => (
                        <TableRow key={it.linha}><TableCell>{it.linha}</TableCell><TableCell>{it.nome} <span className="text-muted-foreground">({it.matricula})</span></TableCell>
                          <TableCell>{it.rubrica}</TableCell><TableCell className="text-right tabular">{it.valor}</TableCell><TableCell>{it.ate ?? ""}</TableCell></TableRow>
                      ))}
                    </TableBody>
                  </Table>
                </div>
              )}
            </div>
          )}
        </DialogBody>
      </DialogContent>
    </Dialog>
  );
}
