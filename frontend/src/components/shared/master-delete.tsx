"use client";

/** Lixeira do MASTER: mostra o que sai junto e exclui com a senha do MASTER e um motivo (fica na auditoria). */
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Loader2, Trash2 } from "lucide-react";

import { useSession } from "@/components/providers/session-provider";
import { FormField } from "@/components/shared/form-field";
import { Button } from "@/components/ui/button";
import { Dialog, DialogBody, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input, Textarea } from "@/components/ui/input";
import { api } from "@/lib/api";

type Preview = { registro: string; tipo: string; pode_excluir: boolean; removidos?: { tipo: string; quantidade: number }[];
  bloqueios?: { tipo: string; quantidade: number; exemplos: string[] }[] };

/** `endpoint` = o mesmo endereço da API que a tela usa para a lista (ex.: "organs"). */
export function MasterDeleteButton({ endpoint, id, onDone }: { endpoint: string; id: string; onDone: () => void }) {
  const { me } = useSession();
  const [open, setOpen] = useState(false);
  if (!me?.user.is_master) return null;
  return (
    <>
      <Button variant="ghost" size="icon" className="h-7 w-7" aria-label="Excluir (MASTER)" title="Excluir (só MASTER)" onClick={() => setOpen(true)}>
        <Trash2 className="text-destructive" />
      </Button>
      {open && <MasterDeleteDialog endpoint={endpoint} id={id} onClose={() => setOpen(false)} onDone={onDone} />}
    </>
  );
}

function MasterDeleteDialog({ endpoint, id, onClose, onDone }: { endpoint: string; id: string; onClose: () => void; onDone: () => void }) {
  const [info, setInfo] = useState<Preview | null>(null);
  const [err, setErr] = useState("");
  const [motivo, setMotivo] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api<Preview>("admin/exclusao", { method: "POST", body: { endpoint, id } }).then(setInfo).catch((e) => setErr((e as Error).message));
  }, [endpoint, id]);
  const go = async () => {
    setBusy(true);
    try {
      await api("admin/exclusao", { method: "POST", body: { endpoint, id, confirmar: true, password, motivo } });
      toast.success("Excluído. O registro fica na auditoria.");
      onDone(); onClose();
    } catch (e) { toast.error((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <Dialog open onOpenChange={(v) => !v && onClose()}>
      <DialogContent size="md">
        <DialogHeader>
          <DialogTitle>Excluir definitivamente</DialogTitle>
          <DialogDescription>{info ? `${info.tipo}: ${info.registro}` : "Verificando o que sai junto…"}</DialogDescription>
        </DialogHeader>
        <DialogBody className="space-y-3 text-xs">
          {err && <p className="text-critical">{err}</p>}
          {!info && !err && <Loader2 className="animate-spin" />}
          {info && !info.pode_excluir && (
            <div className="rounded border border-critical/40 bg-critical/5 p-2">
              <p className="mb-1 font-medium">Não pode ser excluído: outros registros ainda usam este.</p>
              {info.bloqueios?.map((b) => <div key={b.tipo}>• {b.quantidade} {b.tipo}{b.exemplos.length ? ` (ex.: ${b.exemplos.join("; ")})` : ""}</div>)}
              <p className="mt-1 text-muted-foreground">Exclua ou corrija esses registros antes, ou apenas inative este cadastro.</p>
            </div>
          )}
          {info?.pode_excluir && (
            <>
              <div className="rounded border border-warning-border bg-warning-soft p-2">
                <p className="mb-1 font-medium">Será apagado (não há como desfazer):</p>
                {info.removidos?.map((r) => <div key={r.tipo}>• {r.quantidade} {r.tipo}</div>)}
                <p className="mt-1 text-muted-foreground">Os dados apagados ficam guardados na auditoria, com o seu nome e o motivo.</p>
              </div>
              <FormField label="Motivo" required><Textarea value={motivo} onChange={(e) => setMotivo(e.target.value)} placeholder="Ex.: cadastrado por engano / dado de teste" /></FormField>
              <FormField label="Sua senha (MASTER)" required><Input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} /></FormField>
              <div className="flex justify-end gap-2">
                <Button variant="outline" onClick={onClose}>Cancelar</Button>
                <Button variant="destructive" onClick={go} disabled={busy || motivo.trim().length < 10 || !password}>{busy ? <Loader2 className="animate-spin" /> : <Trash2 />} Excluir</Button>
              </div>
            </>
          )}
        </DialogBody>
      </DialogContent>
    </Dialog>
  );
}
