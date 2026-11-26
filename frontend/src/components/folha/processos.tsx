"use client";

/** Abertura do processo do tipo Folha de Pagamento (dentro de Protocolo › Abrir processo). A folha é sempre calculada pelo motor do sistema. */
import { useRouter } from "next/navigation";
import { useState } from "react";
import useSWR from "swr";
import { toast } from "sonner";
import { Loader2 } from "lucide-react";

import { FormField } from "@/components/shared/form-field";
import { Button } from "@/components/ui/button";
import { Dialog, DialogBody, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input, Select, Textarea } from "@/components/ui/input";
import { api, fetcher } from "@/lib/api";
import { MONTHS } from "@/lib/format";
import { PRIORITY } from "@/lib/options";

export type Summary = { id: string; processo: string; processo_id: string; categoria: string; categoria_display: string; modalidade: string; modalidade_display: string;
  competencia: string; ano: number; mes: number; onde: string; fundo: string; situacao: string; situacao_display: string; sequencia: number | null; setor: string; beneficiarios: number;
  proventos: string; descontos: string; liquido: string };
type Opt = { valor: string; nome: string };
type Ref = { id: string; nome: string };
export type Options = { categorias: Opt[]; modalidades: Opt[]; motivos: Opt[]; massas: Ref[]; orgaos: Ref[]; setores: Ref[];
  folhas_livres: { id: string; tipo: string; nome: string; situacao: string }[]; rubricas_beneficios: { codigo: string; nome: string; tipo: string }[];
  rubricas_ativos: { codigo: string; nome: string; tipo: string }[]; tipos_registro: Opt[] };

export const situationVariant = (s: string) => (s === "CONCLUIDA" || s === "COMPROVADO" ? "success" : s === "ELABORACAO" ? "neutral" : s === "PROCESSANDO" || s === "INSTRUCAO" || s === "FECHADA" ? "info" : "warning") as "success" | "neutral" | "info" | "warning";
const now = new Date();
type Mode = "nova" | "vincular";
const SUPPLEMENTARY = ["SUPLEMENTAR", "DIFERENCAS"];

function useSubmit() {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const go = async (path: string, body: object) => {
    setBusy(true);
    try {
      const r = await api<{ processo_id: string; processo: string }>(path, { method: "POST", body });
      toast.success(`Processo ${r.processo} aberto.`);
      router.push(`/protocolo/processos/${r.processo_id}`);
    } catch (e) { toast.error((e as Error).message); setBusy(false); }
  };
  return { busy, go };
}

function Where({ opts, categoria, value, onChange }: { opts: Options; categoria: string; value: string; onChange: (v: string) => void }) {
  const list = categoria === "ATIVOS" ? opts.orgaos : opts.massas;
  return (
    <FormField label={categoria === "ATIVOS" ? "Órgão" : "Massa (fundo)"} required>
      <Select value={value} onChange={(e) => onChange(e.target.value)}><option value="">Selecione</option>{list.map((x) => <option key={x.id} value={x.id}>{x.nome}</option>)}</Select>
    </FormField>
  );
}

function Competence({ ano, mes, setAno, setMes, label = "Competência" }: { ano: number; mes: number; setAno: (v: number) => void; setMes: (v: number) => void; label?: string }) {
  return (
    <FormField label={label} required>
      <div className="flex gap-2">
        <Select value={mes} onChange={(e) => setMes(Number(e.target.value))}>{MONTHS.map((m, i) => <option key={m} value={i + 1}>{m}</option>)}</Select>
        <Input type="number" className="w-24" value={ano} onChange={(e) => setAno(Number(e.target.value))} />
      </div>
    </FormField>
  );
}

type SuppState = { tipo: string; motivo: string; fundamento: string; documento: string; de: string; ate: string };
function SupplementFields({ opts, s, set }: { opts: Options; s: SuppState; set: (k: keyof SuppState, v: string) => void }) {
  return (
    <>
      <FormField label="Tipo de suplementação" required>
        <Select value={s.tipo} onChange={(e) => set("tipo", e.target.value)}><option value="">Selecione</option>{opts.motivos.map((m) => <option key={m.valor} value={m.valor}>{m.nome}</option>)}</Select>
      </FormField>
      <div className="grid grid-cols-2 gap-2">
        <FormField label="Referência: de" required><Input value={s.de} onChange={(e) => set("de", e.target.value)} placeholder="01/2026" /></FormField>
        <FormField label="até" required><Input value={s.ate} onChange={(e) => set("ate", e.target.value)} placeholder="03/2026" /></FormField>
      </div>
      <FormField label="Motivo da suplementação" required className="sm:col-span-2"><Textarea value={s.motivo} onChange={(e) => set("motivo", e.target.value)} /></FormField>
      <FormField label="Fundamentação administrativa ou legal" required><Input value={s.fundamento} onChange={(e) => set("fundamento", e.target.value)} /></FormField>
      <FormField label="Documento que fundamenta o pagamento" required><Input value={s.documento} onChange={(e) => set("documento", e.target.value)} placeholder="Ex.: Parecer 12/2026" /></FormField>
    </>
  );
}

const useSupp = () => {
  const [s, setS] = useState<SuppState>({ tipo: "", motivo: "", fundamento: "", documento: "", de: "", ate: "" });
  return { s, set: (k: keyof SuppState, v: string) => setS((o) => ({ ...o, [k]: v })) };
};
const suppBody = (s: SuppState) => ({ tipo: s.tipo, motivo: s.motivo, fundamento: s.fundamento, documento: s.documento, referencia_de: s.de, referencia_ate: s.ate });

/** Campos do tipo Folha de Pagamento no "Abrir processo": o assunto e o interessado saem da folha escolhida. */
export function PayrollOpenForm({ setor, onClose }: { setor: string; onClose: () => void }) {
  const { data: opts } = useSWR<Options>("folha/processos/opcoes", fetcher);
  const [mode, setMode] = useState<Mode>("nova");
  const [categoria, setCategoria] = useState("BENEFICIOS");
  const [modalidade, setModalidade] = useState("MENSAL");
  const [ano, setAno] = useState(now.getFullYear());
  const [mes, setMes] = useState(now.getMonth() + 1);
  const [onde, setOnde] = useState("");
  const [fundo, setFundo] = useState("");
  const [percentual, setPercentual] = useState("50");
  const [folha, setFolha] = useState("");
  const [prioridade, setPrioridade] = useState("NORMAL");
  const [externo, setExterno] = useState("");
  const [descricao, setDescricao] = useState("");
  const { s, set } = useSupp();
  const { busy, go } = useSubmit();
  if (!opts) return <div className="sm:col-span-2"><Loader2 className="animate-spin" /></div>;
  const modalidades = opts.modalidades.filter((m) => categoria === "ATIVOS" || m.valor !== "ADIANTAMENTO_13");
  const suplementar = mode === "nova" && SUPPLEMENTARY.includes(modalidade);
  const chosen = opts.folhas_livres.find((f) => f.id === folha);
  const where = { [categoria === "ATIVOS" ? "orgao" : "massa"]: onde };
  const common = { setor, fundo, prioridade, numero_externo: externo, descricao };
  const submit = () => {
    if (mode === "vincular") return go("folha/processos", { ...common, folha, folha_tipo: chosen?.tipo });
    if (suplementar) return go("folha/processos/suplementar", { ...common, ...where, ...suppBody(s), categoria, modalidade, ano, mes });
    return go("folha/processos", { ...common, ...where, categoria, modalidade, ano, mes, percentual });
  };
  const ok = !!setor && (mode === "vincular" ? !!chosen : !!onde && (!suplementar || !!s.tipo));
  return (
    <>
      <FormField label="O que deseja fazer" required className="sm:col-span-2">
        <Select value={mode} onChange={(e) => setMode(e.target.value as Mode)}>
          <option value="nova">Gerar nova folha</option>
          <option value="vincular">Vincular folha já gerada (não recalcula)</option>
        </Select>
      </FormField>
      {mode === "vincular" ? (
        <FormField label="Folha" required className="sm:col-span-2">
          <Select value={folha} onChange={(e) => setFolha(e.target.value)}><option value="">Selecione</option>{opts.folhas_livres.map((f) => <option key={f.id} value={f.id}>{f.nome} ({f.situacao})</option>)}</Select>
        </FormField>
      ) : (
        <>
          <FormField label="Categoria de beneficiários" required>
            <Select value={categoria} onChange={(e) => { setCategoria(e.target.value); setOnde(""); setModalidade("MENSAL"); }}>{opts.categorias.map((c) => <option key={c.valor} value={c.valor}>{c.nome}</option>)}</Select>
          </FormField>
          <Where opts={opts} categoria={categoria} value={onde} onChange={setOnde} />
          <Competence ano={ano} mes={mes} setAno={setAno} setMes={setMes} label={suplementar ? "Competência de pagamento" : "Competência"} />
          <FormField label="Modalidade" required>
            <Select value={modalidade} onChange={(e) => setModalidade(e.target.value)}>{modalidades.map((c) => <option key={c.valor} value={c.valor}>{c.nome}</option>)}</Select>
          </FormField>
          {modalidade === "ADIANTAMENTO_13" && <FormField label="Percentual do adiantamento"><Input value={percentual} onChange={(e) => setPercentual(e.target.value)} /></FormField>}
          {suplementar && <SupplementFields opts={opts} s={s} set={set} />}
        </>
      )}
      <FormField label="Fundo / fonte"><Input value={fundo} onChange={(e) => setFundo(e.target.value)} placeholder="Ex.: Fonte 1.802 — Fundo Financeiro" /></FormField>
      <FormField label="Prioridade">
        <Select value={prioridade} onChange={(e) => setPrioridade(e.target.value)}>{PRIORITY.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</Select>
      </FormField>
      <FormField label="Nº de origem / externo"><Input value={externo} onChange={(e) => setExterno(e.target.value)} /></FormField>
      <FormField label="Descrição"><Input value={descricao} onChange={(e) => setDescricao(e.target.value)} /></FormField>
      <div className="flex justify-end gap-2 sm:col-span-2">
        <Button variant="outline" onClick={onClose}>Cancelar</Button>
        <Button disabled={busy || !ok} onClick={submit}>{busy && <Loader2 className="animate-spin" />} Abrir processo</Button>
      </div>
    </>
  );
}

/** Suplementar aberta a partir do processo da folha principal: já vem com categoria, competência e órgão/massa. */
export function SupplementDialog({ opts, onClose, principal }: { opts: Options; onClose: () => void; principal: Summary & { onde_id?: string } }) {
  const [ano, setAno] = useState(principal.ano);
  const [mes, setMes] = useState(principal.mes);
  const [onde, setOnde] = useState(principal.onde_id ?? "");
  const [setor, setSetor] = useState("");
  const [fundo, setFundo] = useState(principal.fundo);
  const { s, set } = useSupp();
  const { busy, go } = useSubmit();
  return (
    <Dialog open onOpenChange={(v) => !v && onClose()}>
      <DialogContent size="lg">
        <DialogHeader>
          <DialogTitle>Abrir folha suplementar</DialogTitle>
          <DialogDescription>Processo próprio, com empenho e pagamento individualizados, ligado a este processo. Depois escolha só quem recebe.</DialogDescription>
        </DialogHeader>
        <DialogBody className="grid gap-3 sm:grid-cols-2">
          <Where opts={opts} categoria={principal.categoria} value={onde} onChange={setOnde} />
          <Competence ano={ano} mes={mes} setAno={setAno} setMes={setMes} label="Competência de pagamento" />
          <SupplementFields opts={opts} s={s} set={set} />
          <FormField label="Fundo / fonte"><Input value={fundo} onChange={(e) => setFundo(e.target.value)} /></FormField>
          <FormField label="Setor de destino" required>
            <Select value={setor} onChange={(e) => setSetor(e.target.value)}><option value="">Selecione</option>{opts.setores.map((x) => <option key={x.id} value={x.id}>{x.nome}</option>)}</Select>
          </FormField>
          <div className="flex justify-end gap-2 sm:col-span-2">
            <Button variant="outline" onClick={onClose}>Cancelar</Button>
            <Button disabled={busy || !onde || !setor || !s.tipo} onClick={() => go("folha/processos/suplementar", { ...suppBody(s), categoria: principal.categoria, ano, mes, setor, fundo, principal: principal.id, [principal.categoria === "ATIVOS" ? "orgao" : "massa"]: onde })}>{busy && <Loader2 className="animate-spin" />} Abrir suplementar</Button>
          </div>
        </DialogBody>
      </DialogContent>
    </Dialog>
  );
}
