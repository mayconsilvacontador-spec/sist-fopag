"use client";

/**
 * CONFIGURAÇÃO DO RPPS para a Deliberação 260 — o que muda de um RPPS para outro (dados, alíquotas, datas do regime,
 * legislação, nomes das rubricas da ficha, natureza do tempo, fatores e tabelas federais). Backend: `leitura/rpps.py`.
 */
import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import useSWR from "swr";
import { toast } from "sonner";
import { AlertTriangle, Building2, CheckCircle2, Circle, Loader2, Plus, Save, Settings2, Upload } from "lucide-react";

import { AliquotasEditor } from "@/components/arrecadacao/aliquotas-editor";
import { useSession } from "@/components/providers/session-provider";
import { FormField } from "@/components/shared/form-field";
import { PageHeader } from "@/components/shared/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Checkbox, Input, Select, Textarea } from "@/components/ui/input";
import { api, fetcher } from "@/lib/api";
import { cn } from "@/lib/utils";

type Secao = {
  chave: string; titulo: string; ok: boolean; obrigatorio: boolean; falta: string[]; avisos?: string[];
  valores: Record<string, unknown>; padrao?: Record<string, string>;
};
type Status = { instituicao: string; secoes: Secao[]; pronto: boolean; prontas: number; obrigatorias: number; pode_criar_rpps: boolean };

const KEY = "deliberacao260/rpps";
const UFS = ["AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO", "MA", "MG", "MS", "MT", "PA", "PB", "PE", "PI", "PR", "RJ", "RN", "RO", "RR", "RS", "SC", "SE", "SP", "TO"];
const HELP: Record<string, string> = {
  dados: "O código SIGFIS da unidade gestora vai no início de cada linha dos arquivos do FATIMA.",
  aliquotas: "Quando a ficha só traz o DESCONTO previdenciário, a base é calculada por desconto ÷ alíquota do mês. Cadastre todas as alíquotas desde 07/1994.",
  datas: "Antes do início do RPPS, o tempo no órgão é INSS (órgão de origem). Antes da reforma local, a média usa os 80% maiores salários; depois, 100%.",
  legislacao: "Texto que já vem preenchido no item “Legislação local” de cada remessa (pode ser trocado em cada processo).",
  ficha: "Nomes que o seu RPPS usa na ficha financeira para a BASE ou o DESCONTO previdenciário, além dos que o sistema já reconhece.",
  natureza: "Códigos da natureza do tempo de serviço no FATIMA para o tempo no próprio órgão, antes e depois do RPPS.",
  fatores: "Tabela mensal de atualização dos salários de contribuição (Ministério da Previdência). Arquivo CSV competencia;fator.",
  forma: "Como a equipe deste RPPS monta a remessa: lendo o PDF do processo, digitando os dados num formulário passo a passo, ou as duas formas (escolhida em cada processo).",
  federais: "Teto do RGPS e salário mínimo de cada mês: limites da média. O sistema já tem as séries desde 07/1994.",
};

/** Aviso na lista de remessas quando a configuração obrigatória não está completa. */
export function RppsReadyBanner() {
  const { data } = useSWR<Status>(KEY, fetcher);
  if (!data || data.pronto) return null;
  return (
    <Card className="mb-4 border-warning-border bg-warning-soft">
      <CardContent className="flex flex-wrap items-center gap-3 p-3 text-sm">
        <AlertTriangle className="h-5 w-5 text-warning" />
        <div className="mr-auto">
          <b>Configure o RPPS antes da primeira remessa</b> ({data.prontas} de {data.obrigatorias} partes obrigatórias prontas).
          <div className="text-xs text-muted-foreground">Sem alíquotas, datas do regime e código SIGFIS, os salários e os arquivos podem sair errados.</div>
        </div>
        <Button asChild size="sm"><Link href="/deliberacao260/configuracao"><Settings2 /> Configurar o RPPS</Link></Button>
      </CardContent>
    </Card>
  );
}

export function RppsConfig() {
  const { can, me } = useSession();
  const { data, mutate } = useSWR<Status>(KEY, fetcher);
  const edit = can("concessao.rpps_config", "editar");
  const [open, setOpen] = useState<string | null>(null);
  useEffect(() => {
    if (data && open === null) setOpen(data.secoes.find((s) => s.obrigatorio && !s.ok)?.chave ?? "dados");
  }, [data, open]);
  const save = async (secao: string, body: Record<string, unknown>) => {
    try {
      await mutate(await api<Status>(KEY, { method: "POST", body: { secao, ...body } }), false);
      toast.success("Configuração gravada.");
      return true;
    } catch (e) { toast.error((e as Error).message); return false; }
  };
  const pct = data ? Math.round((100 * data.prontas) / Math.max(1, data.obrigatorias)) : 0;
  return (
    <>
      <PageHeader title="Configuração do RPPS"
        description="Alíquotas e peculiaridades do seu RPPS para a remessa da Deliberação 260. Cada RPPS configura uma vez; tudo fica na auditoria."
        breadcrumb={[{ label: "Deliberação 260 (TCE-RJ)" }, { label: "Configuração do RPPS" }]} />
      {!data ? <Loader2 className="animate-spin" /> : (
        <div className="grid gap-4 xl:grid-cols-12">
          <div className="space-y-3 xl:col-span-4">
            <Card><CardContent className="space-y-2 p-4">
              <div className="flex items-center gap-2">
                <Building2 className="h-5 w-5 text-primary" />
                <div className="mr-auto font-semibold">{data.instituicao}</div>
                <Badge variant={data.pronto ? "success" : "warning"}>{data.pronto ? "Pronto para usar" : "Configuração pendente"}</Badge>
              </div>
              <div className="h-2 overflow-hidden rounded-full bg-muted">
                <div className={cn("h-full rounded-full", data.pronto ? "bg-success" : "bg-warning")} style={{ width: `${pct}%` }} />
              </div>
              <div className="text-2xs text-muted-foreground">{data.prontas} de {data.obrigatorias} partes obrigatórias prontas</div>
            </CardContent></Card>
            <Card><CardContent className="p-2">
              {data.secoes.map((s, i) => (
                <button key={s.chave} type="button" onClick={() => setOpen(s.chave)}
                  className={cn("flex w-full items-center gap-2 rounded-md px-2 py-2 text-left text-sm hover:bg-muted", open === s.chave && "bg-muted font-semibold")}>
                  {s.ok ? <CheckCircle2 className="h-4 w-4 shrink-0 text-success" /> : s.obrigatorio ? <AlertTriangle className="h-4 w-4 shrink-0 text-warning" />
                    : <Circle className="h-4 w-4 shrink-0 text-muted-foreground" />}
                  <span className="mr-auto">{i + 1}. {s.titulo}</span>
                  {!s.obrigatorio && <span className="text-2xs font-normal text-muted-foreground">opcional</span>}
                </button>
              ))}
            </CardContent></Card>
            {data.pode_criar_rpps && <NewRpps />}
            {me?.edicao === "DELIBERACAO260" && (
              <p className="px-1 text-2xs text-muted-foreground">Usuários do RPPS: Administração › Usuários. Cada RPPS só vê as próprias remessas.</p>)}
          </div>
          <div className="xl:col-span-8">
            {data.secoes.filter((s) => s.chave === open).map((s) => (
              <Card key={s.chave}><CardContent className="space-y-3 p-4 text-sm">
                <div>
                  <h2 className="text-base font-bold text-primary-strong">{s.titulo}</h2>
                  <p className="text-xs text-muted-foreground">{HELP[s.chave]}</p>
                </div>
                {s.falta.length > 0 && <div className="rounded bg-warning-soft px-2 py-1 text-xs text-warning">Falta: {s.falta.join("; ")}</div>}
                {(s.avisos ?? []).map((a) => <div key={a} className="rounded bg-warning-soft px-2 py-1 text-xs text-warning">{a}</div>)}
                <SectionForm s={s} edit={edit} save={save} onChanged={() => mutate()} />
              </CardContent></Card>
            ))}
          </div>
        </div>
      )}
    </>
  );
}

function SectionForm({ s, edit, save, onChanged }: {
  s: Secao; edit: boolean; save: (secao: string, body: Record<string, unknown>) => Promise<boolean>; onChanged: () => void;
}) {
  const v = s.valores as Record<string, string | number | boolean | null>;
  const [f, setF] = useState<Record<string, string | boolean>>({});
  useEffect(() => {
    const init: Record<string, string | boolean> = {};
    for (const [k, x] of Object.entries(s.valores)) if (typeof x === "string" || typeof x === "boolean") init[k] = x;
    setF(init);
  }, [s]);
  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) => setF((x) => ({ ...x, [k]: e.target.value }));
  const str = (k: string) => String(f[k] ?? "");
  const [busy, setBusy] = useState(false);
  const go = async (body: Record<string, unknown>) => { setBusy(true); await save(s.chave, body); setBusy(false); };
  const saveBtn = (body: () => Record<string, unknown>) => edit && (
    <Button size="sm" disabled={busy} onClick={() => go(body())}>{busy ? <Loader2 className="animate-spin" /> : <Save />} Gravar</Button>);

  if (s.chave === "dados") {
    const fields: [string, string, string?][] = [["name", "Razão social"], ["short_name", "Sigla"], ["ente_name", "Ente federativo", "Município de ..."],
      ["cnpj", "CNPJ do RPPS"], ["city", "Cidade"], ["sigfis_code", "Código SIGFIS (unidade gestora)", "até 4 dígitos"]];
    return (
      <>
        <div className="grid gap-3 sm:grid-cols-2">
          {fields.map(([k, label, ph]) => (
            <FormField key={k} label={label} htmlFor={`r-${k}`} required={["name", "short_name", "city", "sigfis_code"].includes(k)}>
              <Input id={`r-${k}`} value={str(k)} onChange={set(k)} placeholder={ph} disabled={!edit} />
            </FormField>))}
          <FormField label="UF" htmlFor="r-uf" required>
            <Select id="r-uf" value={str("uf")} onChange={set("uf")} disabled={!edit}><option value="">—</option>{UFS.map((u) => <option key={u}>{u}</option>)}</Select>
          </FormField>
        </div>
        {saveBtn(() => Object.fromEntries(fields.map(([k]) => [k, str(k)]).concat([["uf", str("uf")]])))}
      </>
    );
  }
  if (s.chave === "aliquotas") return <AliquotasEditor onlyServidor onChanged={onChanged} />;
  if (s.chave === "datas") {
    const sem = Boolean(f.sem_reforma);
    return (
      <>
        <div className="grid gap-3 sm:grid-cols-2">
          <FormField label="Início do RPPS (lei de criação do regime próprio)" htmlFor="r-ini" required>
            <Input id="r-ini" type="date" value={str("inicio_rpps")} onChange={set("inicio_rpps")} disabled={!edit} />
          </FormField>
          <FormField label="Início da vigência da reforma local (EC 103)" htmlFor="r-ref" hint="Data em que a lei local que adotou a reforma passou a valer.">
            <Input id="r-ref" type="date" value={sem ? "" : str("reforma")} onChange={set("reforma")} disabled={!edit || sem} />
          </FormField>
        </div>
        <label className="flex items-center gap-2 text-sm">
          <Checkbox checked={sem} onChange={(e) => setF((x) => ({ ...x, sem_reforma: e.target.checked }))} disabled={!edit} />
          O RPPS ainda não fez a reforma (todas as aposentadorias pela regra anterior: média dos 80% maiores)
        </label>
        <FormField label="Regime estatutário (forma de admissão)" htmlFor="r-marco"
          hint={`Quem ingressou antes desta data entrou sem concurso para o cargo ("Nomeação direta"); depois, "Concurso público". Vazio = usa o início do RPPS${s.valores.marco_concurso_usado ? ` (hoje: ${new Date(`${String(s.valores.marco_concurso_usado)}T12:00`).toLocaleDateString("pt-BR")})` : ""}.`}>
          <Input id="r-marco" type="date" className="max-w-xs" value={str("marco_concurso")} onChange={set("marco_concurso")} disabled={!edit} />
        </FormField>
        {saveBtn(() => ({ inicio_rpps: str("inicio_rpps"), reforma: sem ? "" : str("reforma"), sem_reforma: sem, marco_concurso: str("marco_concurso") }))}
      </>
    );
  }
  if (s.chave === "forma") {
    const opts: [string, string, string][] = [
      ["AMBOS", "Leitor de documentos e digitação", "Em cada processo a equipe escolhe: enviar o PDF para o sistema ler ou digitar os dados."],
      ["DIGITACAO", "Só digitação", "O RPPS não tem os processos digitalizados: os dados são digitados num formulário passo a passo."],
      ["LEITOR", "Só leitor de documentos", "Todo processo é enviado em PDF; o sistema lê e a equipe confere."]];
    return (
      <>
        <div className="space-y-2" role="radiogroup" aria-label="Forma de trabalho">
          {opts.map(([k, t, d]) => (
            <label key={k} className={cn("flex cursor-pointer items-start gap-3 rounded-md border p-3", str("forma") === k && "border-primary bg-primary-soft/40")}>
              <input type="radio" name="forma" className="mt-1" checked={str("forma") === k} disabled={!edit} onChange={() => setF((x) => ({ ...x, forma: k }))} />
              <span><span className="block font-medium">{t}</span><span className="text-xs text-muted-foreground">{d}</span></span>
            </label>))}
        </div>
        {saveBtn(() => ({ forma: str("forma") }))}
      </>
    );
  }
  if (s.chave === "legislacao") {
    return (
      <>
        <FormField label="Legislação local que fundamenta as concessões" htmlFor="r-leg">
          <Textarea id="r-leg" rows={4} value={str("legislacao_local")} onChange={set("legislacao_local")} disabled={!edit}
            placeholder="Ex.: Lei Complementar nº ..., de ...; Lei nº ... (regime próprio do município)" />
        </FormField>
        {saveBtn(() => ({ legislacao_local: str("legislacao_local") }))}
      </>
    );
  }
  if (s.chave === "ficha") {
    return (
      <>
        <div className="grid gap-3 sm:grid-cols-2">
          <FormField label="Rubricas de BASE previdenciária (uma por linha)" htmlFor="r-tb" hint={`Já reconhecidas: ${s.padrao?.base ?? ""}`}>
            <Textarea id="r-tb" rows={5} value={str("termos_base")} onChange={set("termos_base")} disabled={!edit} placeholder={"BASE IPREV\nSAL CONTRIB"} />
          </FormField>
          <FormField label="Rubricas de DESCONTO previdenciário (uma por linha)" htmlFor="r-td" hint={`Já reconhecidas: ${s.padrao?.desconto ?? ""}`}>
            <Textarea id="r-td" rows={5} value={str("termos_desconto")} onChange={set("termos_desconto")} disabled={!edit} placeholder={"IPREV 14%\nCONTRIB FUNPREV"} />
          </FormField>
        </div>
        <p className="text-2xs text-muted-foreground">Escreva como aparece na ficha (maiúsculas e acentos não importam). Linhas de total e patronal nunca entram.</p>
        {saveBtn(() => ({ termos_base: str("termos_base"), termos_desconto: str("termos_desconto") }))}
      </>
    );
  }
  if (s.chave === "natureza") {
    return (
      <>
        <div className="grid gap-3 sm:grid-cols-2">
          <FormField label="Tempo no órgão ANTES do RPPS" htmlFor="r-n1" hint="Padrão 02 — INSS outros órgãos públicos">
            <Input id="r-n1" value={str("natureza_inss_origem")} onChange={set("natureza_inss_origem")} maxLength={2} disabled={!edit} />
          </FormField>
          <FormField label="Tempo no órgão DEPOIS do RPPS" htmlFor="r-n2" hint="Padrão 05 — RPPS órgão de origem">
            <Input id="r-n2" value={str("natureza_rpps_origem")} onChange={set("natureza_rpps_origem")} maxLength={2} disabled={!edit} />
          </FormField>
        </div>
        {saveBtn(() => ({ natureza_inss_origem: str("natureza_inss_origem"), natureza_rpps_origem: str("natureza_rpps_origem") }))}
      </>
    );
  }
  if (s.chave === "fatores") return <Factors tables={(v.tabelas as unknown as { mes: string; competencias: number }[]) ?? []} edit={edit} onChanged={onChanged} />;
  if (s.chave === "federais") {
    return s.ok ? <p className="flex items-center gap-2 text-success"><CheckCircle2 className="h-4 w-4" /> Séries carregadas. Anos novos: Administração › Parâmetros (rgps.teto e salario_minimo).</p>
      : edit ? <Button size="sm" disabled={busy} onClick={() => go({})}>{busy ? <Loader2 className="animate-spin" /> : <Plus />} Carregar as séries oficiais</Button> : null;
  }
  return null;
}

function Factors({ tables, edit, onChanged }: { tables: { mes: string; competencias: number }[]; edit: boolean; onChanged: () => void }) {
  const [month, setMonth] = useState("");
  const [busy, setBusy] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const upload = async () => {
    const file = fileRef.current?.files?.[0];
    if (!month || !file) { toast.error("Informe o mês da tabela e o arquivo."); return; }
    setBusy(true);
    try {
      const fd = new FormData();
      fd.append("table_month", month);
      fd.append("file", file);
      const res = await fetch("/api/backend/deliberacao260/rpps/fatores", { method: "POST", body: fd, credentials: "same-origin" });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail || Object.values(body).flat().join(" ") || "Falha.");
      toast.success(`${body.fatores} fator(es) importado(s)${body.erros?.length ? `, ${body.erros.length} erro(s)` : ""}.`);
      onChanged();
    } catch (e) { toast.error((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <>
      {tables.length > 0 && (
        <div className="flex flex-wrap gap-2">{tables.map((t) => <Badge key={t.mes} variant="neutral">Tabela {t.mes} · {t.competencias} competências</Badge>)}</div>)}
      {edit && (
        <div className="flex flex-wrap items-end gap-2">
          <FormField label="Mês da tabela" htmlFor="f-mes"><Input id="f-mes" type="month" value={month} onChange={(e) => setMonth(e.target.value)} className="h-8" /></FormField>
          <FormField label="Arquivo CSV (competencia;fator)" htmlFor="f-arq"><Input id="f-arq" ref={fileRef} type="file" accept=".csv,.txt" className="h-8" /></FormField>
          <Button size="sm" disabled={busy} onClick={upload}>{busy ? <Loader2 className="animate-spin" /> : <Upload />} Importar</Button>
        </div>)}
      <p className="text-2xs text-muted-foreground">Exemplo de linha: <code>07/1994;7,123456</code>. Use a tabela do mês do cálculo (data-base da aposentadoria).</p>
    </>
  );
}

/** Só o administrador geral da instalação: cadastra outro RPPS cliente (cada um com as suas remessas e configuração). */
function NewRpps() {
  const [f, setF] = useState({ short_name: "", name: "", ente_name: "", city: "", uf: "RJ", sigfis_code: "" });
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF((x) => ({ ...x, [k]: e.target.value }));
  const create = async () => {
    setBusy(true);
    try {
      const r = await api<{ sigla: string }>(`${KEY}/novo`, { method: "POST", body: f });
      toast.success(`RPPS ${r.sigla} cadastrado. Troque de instituição no topo da tela para configurá-lo e criar os usuários.`);
      setF({ short_name: "", name: "", ente_name: "", city: "", uf: "RJ", sigfis_code: "" });
    } catch (e) { toast.error((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <Card><CardContent className="space-y-2 p-4 text-sm">
      <div className="font-semibold">Novo RPPS cliente</div>
      <p className="text-2xs text-muted-foreground">Só o administrador geral vê este quadro. O RPPS novo começa com as tabelas federais carregadas.</p>
      <div className="grid gap-2 sm:grid-cols-2">
        <Input value={f.short_name} onChange={set("short_name")} placeholder="Sigla" aria-label="Sigla" />
        <Input value={f.sigfis_code} onChange={set("sigfis_code")} placeholder="Código SIGFIS" aria-label="Código SIGFIS" />
        <Input className="sm:col-span-2" value={f.name} onChange={set("name")} placeholder="Razão social" aria-label="Razão social" />
        <Input value={f.city} onChange={set("city")} placeholder="Cidade" aria-label="Cidade" />
        <Select value={f.uf} onChange={set("uf")} aria-label="UF">{UFS.map((u) => <option key={u}>{u}</option>)}</Select>
        <Input className="sm:col-span-2" value={f.ente_name} onChange={set("ente_name")} placeholder="Ente (Município de ...)" aria-label="Ente" />
      </div>
      <Button size="sm" disabled={busy || !f.short_name || !f.name} onClick={create}>{busy ? <Loader2 className="animate-spin" /> : <Plus />} Cadastrar RPPS</Button>
    </CardContent></Card>
  );
}
