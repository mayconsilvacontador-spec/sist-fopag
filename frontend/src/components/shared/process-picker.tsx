"use client";

/** Escolha do processo do Protocolo que autoriza um ato da folha (lançamento, reajuste, abono, diferenças). */
import { useEffect, useState } from "react";
import Link from "next/link";
import useSWR from "swr";
import { ExternalLink, X } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { fetcher, qs, type Paginated } from "@/lib/api";

type Proc = { id: string; code: string; subject: string; interested_name: string; status_display?: string };

export function ProcessPicker({ value, onChange, placeholder }: {
  value: string | null | undefined; onChange: (id: string | null) => void; placeholder?: string;
}) {
  const [term, setTerm] = useState("");
  const [debounced, setDebounced] = useState("");
  useEffect(() => { const t = setTimeout(() => setDebounced(term.trim()), 300); return () => clearTimeout(t); }, [term]);
  const chosen = useSWR<Proc>(value ? `protocol/processes/${value}` : null, fetcher);
  const list = useSWR<Paginated<Proc>>(!value && debounced.length >= 2 ? `protocol/processes${qs({ search: debounced, page_size: 8 })}` : null, fetcher);
  if (value) {
    const p = chosen.data;
    return (
      <div className="flex items-center justify-between gap-2 rounded border bg-muted/40 px-3 py-1.5 text-xs">
        <span>{p ? <><b className="font-mono">{p.code}</b> — {p.subject} · {p.interested_name}</> : "Carregando…"}</span>
        <span className="flex shrink-0 gap-1">
          <Button asChild size="icon" variant="ghost" title="Abrir o processo"><Link href={`/protocolo/processos/${value}`} target="_blank"><ExternalLink /></Link></Button>
          <Button size="icon" variant="ghost" title="Trocar" onClick={() => onChange(null)}><X /></Button>
        </span>
      </div>
    );
  }
  return (
    <div className="relative">
      <Input placeholder={placeholder ?? "Número (ex.: 15/2026), assunto ou interessado"} value={term} onChange={(e) => setTerm(e.target.value)} />
      {list.data && (
        <ul className="absolute z-30 mt-1 max-h-60 w-full overflow-auto rounded border bg-popover text-xs shadow">
          {list.data.results.map((p) => (
            <li key={p.id}><button type="button" className="w-full px-3 py-1.5 text-left hover:bg-muted" onClick={() => { onChange(p.id); setTerm(""); }}>
              <b className="font-mono">{p.code}</b> — {p.subject} · {p.interested_name}{p.status_display ? ` · ${p.status_display}` : ""}</button></li>
          ))}
          {list.data.results.length === 0 && <li className="px-3 py-2 text-muted-foreground">Nenhum processo encontrado.</li>}
        </ul>
      )}
    </div>
  );
}
