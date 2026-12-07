/** Máscaras de digitação: a pessoa digita só os números e as barras entram sozinhas. */

/** Data: 15032010 → 15/03/2010 (colar 2010-03-15 também vira 15/03/2010). */
export function maskDate(value: string): string {
  const iso = value.trim().match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (iso) return `${iso[3]}/${iso[2]}/${iso[1]}`;
  const d = value.replace(/\D/g, "").slice(0, 8);
  if (d.length <= 2) return d;
  if (d.length <= 4) return `${d.slice(0, 2)}/${d.slice(2)}`;
  return `${d.slice(0, 2)}/${d.slice(2, 4)}/${d.slice(4)}`;
}

/** Competência: 032010 → 03/2010 (colar 2010-03 também vira 03/2010). */
export function maskMonth(value: string): string {
  const iso = value.trim().match(/^(\d{4})-(\d{2})$/);
  if (iso) return `${iso[2]}/${iso[1]}`;
  const d = value.replace(/\D/g, "").slice(0, 6);
  return d.length <= 2 ? d : `${d.slice(0, 2)}/${d.slice(2)}`;
}

/** Máscara pelo tipo do campo ("data" ou "competencia"); outros tipos ficam como digitados. */
export function maskByType(tipo: string | undefined, value: string): string {
  if (tipo === "data") return maskDate(value);
  if (tipo === "competencia") return maskMonth(value);
  return value;
}
