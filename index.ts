// Funcao do Supabase chamada pelo botao "Atualizar agora".
// 1. Confirma que quem pede e membro da lista (regras de acesso do banco).
// 2. Cria um pedido de atualizacao (ou devolve um que ja esteja a correr).
// 3. Pede ao GitHub para correr o workflow "atualizar-agora.yml" com esse pedido.
//
// Segredos (Edge Functions -> Secrets): GITHUB_TOKEN e GITHUB_REPO (ex.: shaiene0201/comparador-precos).
// SUPABASE_URL, SUPABASE_ANON_KEY e SUPABASE_SERVICE_ROLE_KEY sao postos pelo proprio Supabase.

import { createClient } from "npm:@supabase/supabase-js@2";

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "authorization, x-client-info, apikey, content-type",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
};

const resposta = (corpo: unknown, estado = 200) =>
  new Response(JSON.stringify(corpo), { status: estado, headers: { ...CORS, "Content-Type": "application/json" } });

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: CORS });
  if (req.method !== "POST") return resposta({ erro: "Use POST." }, 405);

  const auth = req.headers.get("Authorization") ?? "";
  const url = Deno.env.get("SUPABASE_URL")!;
  const comoUtilizador = createClient(url, Deno.env.get("SUPABASE_ANON_KEY")!, {
    global: { headers: { Authorization: auth } },
  });
  const admin = createClient(url, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!);

  const { data: u } = await comoUtilizador.auth.getUser();
  if (!u?.user) return resposta({ erro: "Sessão inválida. Entre de novo na app." }, 401);

  let listaId = "";
  try { listaId = (await req.json()).lista_id ?? ""; } catch { /* corpo vazio */ }
  if (!listaId) return resposta({ erro: "Falta a lista." }, 400);

  // ja ha um pedido desta lista a correr nos ultimos 30 minutos? devolve esse
  const desde = new Date(Date.now() - 30 * 60_000).toISOString();
  const { data: aCorrer } = await comoUtilizador.from("pedidos_atualizacao").select("*")
    .eq("lista_id", listaId).in("estado", ["pendente", "a_correr"]).gte("criado_em", desde)
    .order("criado_em", { ascending: false }).limit(1);
  if (aCorrer && aCorrer.length) return resposta({ pedido: aCorrer[0], reaproveitado: true });

  // criado como o utilizador: as regras do banco recusam se nao for membro da lista
  const { data: pedido, error } = await comoUtilizador.from("pedidos_atualizacao")
    .insert({ lista_id: listaId, pedido_por: u.user.id }).select("*").single();
  if (error || !pedido) return resposta({ erro: error?.message ?? "Não foi possível criar o pedido." }, 403);

  const repo = Deno.env.get("GITHUB_REPO");
  const token = Deno.env.get("GITHUB_TOKEN");
  if (!repo || !token) {
    await admin.from("pedidos_atualizacao").update({ estado: "erro", nota: "Faltam os segredos GITHUB_REPO/GITHUB_TOKEN na função." }).eq("id", pedido.id);
    return resposta({ erro: "A função ainda não está configurada (segredos do GitHub)." }, 500);
  }

  const gh = await fetch(`https://api.github.com/repos/${repo}/actions/workflows/atualizar-agora.yml/dispatches`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": "comparador-precos",
    },
    body: JSON.stringify({ ref: "main", inputs: { pedido: String(pedido.id) } }),
  });

  if (!gh.ok) {
    const detalhe = (await gh.text()).slice(0, 300);
    await admin.from("pedidos_atualizacao")
      .update({ estado: "erro", nota: `GitHub respondeu ${gh.status}: ${detalhe}`, terminado_em: new Date().toISOString() })
      .eq("id", pedido.id);
    return resposta({ erro: `O GitHub recusou o pedido (${gh.status}). Veja se o token ainda é válido.` }, 502);
  }
  return resposta({ pedido });
});
