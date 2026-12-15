import { createClient } from "@supabase/supabase-js";

// Endereco e chave PUBLICA do projeto. Podem estar no codigo: a seguranca
// vem das regras de acesso (RLS) no banco, nao do segredo desta chave.
const URL = process.env.NEXT_PUBLIC_SUPABASE_URL ?? "https://anweudzhehtiyxoczyda.supabase.co";
const CHAVE = process.env.NEXT_PUBLIC_SUPABASE_KEY ?? "sb_publishable_k9f4-T_1CyPqbpG3r2QLAw_Yn0BIjZV";

export const supabase = createClient(URL, CHAVE, {
  auth: { flowType: "pkce", persistSession: true, detectSessionInUrl: true, autoRefreshToken: true },
});

export const MERCADOS = [
  { id: "continente", nome: "Continente" },
  { id: "pingodoce", nome: "Pingo Doce" },
  { id: "auchan", nome: "Auchan" },
  { id: "mercadona", nome: "Mercadona" },
  { id: "lidl", nome: "Lidl" },
] as const;

export type MercadoId = (typeof MERCADOS)[number]["id"];
export const nomeMercado = (id: string | null) => MERCADOS.find((m) => m.id === id)?.nome ?? "";

export type Lista = { id: string; nome: string; dono: string };
export type Item = {
  id: string; lista_id: string; nome: string; quantidade: number;
  comprado: boolean; mercado: MercadoId | null; criado_em: string; termo_id: number | null;
  embalagem?: string | null;   // embalagem pedida, ex. "24 un", "1 kg", "6 x 1 L" (em destaque no detalhe)
};
export type Favorito = { id: string; nome: string; mercado: MercadoId | null };
export type Perfil = { id: string; nome: string | null; email: string | null; foto: string | null };
