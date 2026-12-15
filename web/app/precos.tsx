"use client";

// Fase 4: precos na lista. Tres visoes (por item, rota mais barata, um mercado so),
// detalhe de cada item com seccoes, excluir/fixar, correcao de preco vista na loja
// e o botao "Atualizar agora".

import { useCallback, useEffect, useMemo, useState } from "react";
import { useVoltar } from "./voltar";
import { supabase, MERCADOS, nomeMercado, type Item } from "@/lib/supabase";

// Mercados cujos precos online valem para Vila Real (Pingo Doce validado em 10/12/2026).
// Um mercado fora desta lista so aparece na visao por item, com aviso, e fica fora dos totais.
const VALE_PARA_VILA_REAL = new Set(["continente", "pingodoce", "auchan", "mercadona", "lidl"]);

export type Produto = {
  id: number; mercado: string; url: string; nome: string; marca: string; embalagem: string;
  unidades: number | null; qtd_unidade: number | null; medida: string | null;
  preco: number | null; preco_antes: number | null; promocao: boolean; promo_texto: string;
  disponivel: boolean; preco_em: string | null; manual?: boolean; criado_por?: string | null;
};
type TP = { termo_id: number; produto_id: number; entra: boolean; certeza: string; motivo: string; seccao: string; produto: Produto };
type Termo = { id: number; nome: string; estado: string; descoberto_em: string | null; nota: string };
type Escolha = { termo_id: number; produto_id: number; tipo: "excluir" | "fixar" };
type Correcao = { id: number; produto_id: number; preco: number; preco_site: number | null; user_id: string; criado_em: string; visto_em?: string };
type Pedido = { id: number; estado: string; total: number; feitos: number; nota: string; criado_em: string };

export type Opcao = {
  produto: Produto; seccao: string; certeza: string; motivo: string;
  preco: number;               // preco efetivo (corrigido na loja ou do site)
  porMedida: number | null;
  correcao: Correcao | null;   // correcao valida, se houver
  fixado: boolean;
};

export type InfoItem = {
  termo: Termo | null;
  opcoes: Opcao[];             // validas, ordenadas por preco por medida
  excluidas: Produto[];
  escolhida: Opcao | null;     // a usada nos totais (fixada, ou a mais barata por medida sem ser pack)
};

export const ChipMercado = ({ id }: { id: string }) => <span className={`chip-mercado m-${id}`}>{nomeMercado(id)}</span>;

const eur = (v: number | null | undefined) => v == null ? "" : `${v.toFixed(2).replace(".", ",")} €`;
const rotuloMedida = (m: string | null) => (m === "un" ? "un" : m ?? "");
const marcaOuNome = (p: Produto) => {
  const m = (p.marca || "").trim();
  if (!m) return p.nome.slice(0, 26);
  return m.toLowerCase() === nomeMercado(p.mercado).toLowerCase() ? "marca própria" : m;
};
const descrEmb = (p: Produto) => {
  if (!p.unidades || !p.qtd_unidade || !p.medida) return p.embalagem;
  if (p.medida === "un") return `${p.unidades} un`;
  const q = `${Number(p.qtd_unidade)}`.replace(".", ",");
  return p.unidades > 1 ? `${p.unidades} x ${q} ${p.medida}` : `${q} ${p.medida}`;
};
/** A quantidade do item (botoes - e +) e o numero de embalagens. */
export const custo = (o: Opcao, qtd: number) => o.preco * qtd;
const ehOvo = (nome: string) => /^\s*ovo/i.test(nome);
const tamanhoEmb = (o: Opcao, item: Item) => {
  const d = descrEmb(o.produto);
  return ehOvo(item.nome) ? d.replace(/ un$/, " ovos") : d;
};

/** Embalagem pedida no item: "24 un", "1 kg", "500 g", "6 x 1 L". */
type Alvo = { unidades: number | null; total: number | null; medida: "kg" | "L" | null; texto: string };
export function lerAlvo(item: Item): Alvo | null {
  const t = (item.embalagem ?? "").trim();
  if (!t) return null;
  const m = t.match(/^(?:(\d+)\s*(?:x|un))?\s*(?:([\d,.]+)\s*(kg|g|L|ml))?$/i);
  if (!m) return null;
  const unidades = m[1] ? Number(m[1]) : null;
  let total: number | null = null, medida: Alvo["medida"] = null;
  if (m[2]) {
    const n = Number(m[2].replace(",", "."));
    const u = m[3].toLowerCase();
    medida = u === "kg" || u === "g" ? "kg" : "L";
    total = u === "g" || u === "ml" ? n / 1000 : n;
  }
  const texto = ehOvo(item.nome) ? t.replace(/ un$/, " ovos") : t;
  return { unidades, total, medida, texto };
}
const perto = (a: number, b: number) => Math.abs(a - b) <= Math.max(0.002, b * 0.01);
export function bateAlvo(o: Opcao, alvo: Alvo): boolean {
  const p = o.produto;
  const un = p.unidades ?? 1;
  if (alvo.unidades != null && un !== alvo.unidades) return false;
  if (alvo.total != null) {
    if (p.medida !== alvo.medida || p.qtd_unidade == null) return false;
    // "1 kg" = embalagem de 1 kg (ou pack que da 1 kg); "6 x 1 L" = 6 unidades de 1 L
    const q = alvo.unidades != null ? Number(p.qtd_unidade) : un * Number(p.qtd_unidade);
    if (!perto(q, alvo.total)) return false;
  }
  return true;
}
/** Valor do tamanho de uma opcao, para agrupar e ordenar ("500 g" -> 0.5; caixa de 12 ovos -> 12). */
const tamanhoValor = (o: Opcao) => {
  const p = o.produto;
  if (p.medida === "un" || !p.qtd_unidade) return p.unidades ?? 1;
  return (p.unidades ?? 1) * Number(p.qtd_unidade);
};

/** Erros de ligacao (internet falhou) com texto claro em vez do tecnico. */
export const ehErroDeRede = (m: string) => /failed to fetch|networkerror|load failed|network request failed|fetch failed/i.test(m);
export async function comRepeticao<T extends { error: unknown }>(fazer: () => Promise<T>): Promise<T> {
  const r = await fazer();
  const msg = (r.error as { message?: string } | null)?.message ?? "";
  if (r.error && ehErroDeRede(msg)) {
    await new Promise((ok) => setTimeout(ok, 2500));
    return fazer();
  }
  return r;
}
/** Pede ao servidor para procurar os precos desta lista (botao "Atualizar agora" e itens novos). */
export async function pedirAtualizacao(listaId: string) {
  return comRepeticao(() => supabase.functions.invoke("pedir-atualizacao", { body: { lista_id: listaId } }));
}

const hojeISO = () => { const d = new Date(); return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10); };
const ddmm = (iso: string) => { const [, m, d] = iso.slice(0, 10).split("-"); return `${d}/${m}`; };
const haQuanto = (iso: string | null) => {
  if (!iso) return "";
  const h = (Date.now() - new Date(iso).getTime()) / 3_600_000;
  if (h < 1) return "há menos de 1 h";
  if (h < 24) return `há ${Math.round(h)} h`;
  const d = Math.round(h / 24);
  return d === 1 ? "há 1 dia" : `há ${d} dias`;
};
const ORDEM_SECCOES = ["individual", "pack", "XL", "L", "M/L", "L/XL", "M", "S/M", "S", "tamanho não indicado"];
const nomeSeccao = (s: string) =>
  s === "individual" ? "Embalagens individuais" : s === "pack" ? "Packs" : s === "tamanho não indicado" ? "Tamanho não indicado" : `Tamanho ${s}`;

// ================================================================ dados

export function usePrecos(listaId: string | null, itens: Item[], onErro: (m: string) => void) {
  const termoIds = useMemo(
    () => [...new Set(itens.map((i) => i.termo_id).filter((x): x is number => x != null))].sort((a, b) => a - b),
    [itens],
  );
  const chaveTermos = termoIds.join(",");
  const [termos, setTermos] = useState<Map<number, Termo>>(new Map());
  const [tps, setTps] = useState<TP[]>([]);
  const [escolhas, setEscolhas] = useState<Escolha[]>([]);
  const [correcoes, setCorrecoes] = useState<Correcao[]>([]);
  const [nomes, setNomes] = useState<Map<string, string>>(new Map());
  const [pedido, setPedido] = useState<Pedido | null>(null);

  const carregar = useCallback(async () => {
    if (!listaId) return;
    const ids = chaveTermos ? chaveTermos.split(",").map(Number) : [];
    if (ids.length === 0) { setTermos(new Map()); setTps([]); }
    else {
      const { data: ts } = await supabase.from("termos").select("id,nome,estado,descoberto_em,nota").in("id", ids);
      setTermos(new Map((ts ?? []).map((t) => [t.id as number, t as Termo])));
      // o servidor devolve no maximo 1000 linhas por pedido: le aos bocados
      const todos: TP[] = [];
      for (let de = 0; ; de += 1000) {
        const { data, error } = await supabase.from("termo_produto")
          .select("termo_id,produto_id,entra,certeza,motivo,seccao,produto:produtos(*)")
          .in("termo_id", ids).eq("entra", true).range(de, de + 999);
        // falha de internet na consulta automatica: nao assusta ninguem, tenta de novo na proxima volta
        if (error) { if (!ehErroDeRede(error.message)) onErro(error.message); break; }
        todos.push(...((data ?? []) as unknown as TP[]));
        if (!data || data.length < 1000) break;
      }
      setTps(todos);
      const pids = [...new Set(todos.map((t) => t.produto_id))];
      if (pids.length) {
        const cs: Correcao[] = [];
        for (let i = 0; i < pids.length; i += 300) {
          const { data } = await supabase.from("correcoes_loja").select("*").in("produto_id", pids.slice(i, i + 300))
            .order("criado_em", { ascending: false });
          cs.push(...((data ?? []) as Correcao[]));
        }
        setCorrecoes(cs);
        const uids = [...new Set([...cs.map((c) => c.user_id),
          ...todos.map((t) => t.produto?.criado_por).filter((x): x is string => !!x)])];
        if (uids.length) {
          const { data: ps } = await supabase.from("perfis").select("id,nome").in("id", uids);
          setNomes(new Map((ps ?? []).map((p) => [p.id as string, ((p.nome as string) ?? "").split(" ")[0]])));
        }
      } else setCorrecoes([]);
    }
    const { data: es } = await supabase.from("escolhas").select("termo_id,produto_id,tipo").eq("lista_id", listaId);
    setEscolhas((es ?? []) as Escolha[]);
    const { data: ped } = await supabase.from("pedidos_atualizacao").select("*").eq("lista_id", listaId)
      .order("criado_em", { ascending: false }).limit(1);
    setPedido(((ped ?? [])[0] as Pedido) ?? null);
  }, [listaId, chaveTermos, onErro]);

  useEffect(() => { carregar(); }, [carregar]);

  // tempo real: progresso do "Atualizar agora", escolhas e correcoes feitas por outras pessoas
  useEffect(() => {
    if (!listaId) return;
    const canal = supabase.channel(`precos-${listaId}`)
      .on("postgres_changes", { event: "*", schema: "public", table: "pedidos_atualizacao", filter: `lista_id=eq.${listaId}` }, (p) => {
        const novo = p.new as Pedido;
        setPedido(novo);
        if (novo?.estado === "feito" || novo?.estado === "erro") carregar();
      })
      .on("postgres_changes", { event: "*", schema: "public", table: "escolhas" }, () => carregar())
      .on("postgres_changes", { event: "*", schema: "public", table: "correcoes_loja" }, () => carregar())
      .subscribe();
    return () => { supabase.removeChannel(canal); };
  }, [listaId, carregar]);

  // itens novos ainda "pendentes": volta a perguntar de vez em quando
  useEffect(() => {
    const haPendentes = [...termos.values()].some((t) => t.estado === "pendente");
    if (!haPendentes) return;
    const t = setInterval(carregar, 60_000);
    return () => clearInterval(t);
  }, [termos, carregar]);

  const infoPorTermo = useMemo(() => {
    const corrValida = new Map<number, Correcao>();
    for (const c of correcoes) {   // ja vem do mais recente para o mais antigo
      if (corrValida.has(c.produto_id)) continue;
      corrValida.set(c.produto_id, c);
    }
    const out = new Map<number, InfoItem>();
    for (const tid of termoIds) {
      const excl = new Set(escolhas.filter((e) => e.termo_id === tid && e.tipo === "excluir").map((e) => e.produto_id));
      const fix = new Set(escolhas.filter((e) => e.termo_id === tid && e.tipo === "fixar").map((e) => e.produto_id));
      const opcoes: Opcao[] = [];
      const excluidas: Produto[] = [];
      for (const tp of tps.filter((x) => x.termo_id === tid)) {
        const p = tp.produto;
        if (!p) continue;
        if (excl.has(p.id)) { excluidas.push(p); continue; }
        if (!p.disponivel || p.preco == null) continue;
        let c = corrValida.get(p.id) ?? null;
        // a correcao deixa de valer quando o site muda o preco
        if (c && c.preco_site != null && Math.abs(Number(c.preco_site) - Number(p.preco)) > 0.001) c = null;
        const preco = c ? Number(c.preco) : Number(p.preco);
        const total = p.unidades && p.qtd_unidade ? p.unidades * Number(p.qtd_unidade) : null;
        opcoes.push({
          produto: p, seccao: tp.seccao, certeza: tp.certeza, motivo: tp.motivo,
          preco, porMedida: total ? preco / total : null, correcao: c, fixado: fix.has(p.id),
        });
      }
      opcoes.sort((a, b) => (a.porMedida ?? Infinity) - (b.porMedida ?? Infinity) || a.preco - b.preco);
      out.set(tid, { termo: termos.get(tid) ?? null, opcoes, excluidas, escolhida: null });
    }
    return out;
  }, [termoIds, tps, escolhas, correcoes, termos]);

  return { infoPorTermo, pedido, setPedido, recarregar: carregar, nomes };
}

/** A opcao usada nos totais: a fixada; senao a mais barata por medida que nao seja pack (os packs ficam como dica). */
export type Ordem = "medida" | "embalagem";

export function escolher(info: InfoItem | undefined, mercado: string | null, ordem: Ordem = "medida"): Opcao | null {
  if (!info) return null;
  const validas = info.opcoes.filter((o) => (!mercado || o.produto.mercado === mercado) && VALE_PARA_VILA_REAL.has(o.produto.mercado));
  const fixada = validas.find((o) => o.fixado);
  if (fixada) return fixada;
  // ovos pequenos (S) so entram nos totais se forem a unica opcao; packs ficam como dica
  const ordenadas = ordem === "embalagem" ? [...validas].sort((a, b) => a.preco - b.preco) : validas;
  const normais = ordenadas.filter((o) => o.seccao !== "pack" && o.seccao !== "S" && o.seccao !== "S/M");
  return normais[0] ?? ordenadas.find((o) => o.seccao !== "pack") ?? ordenadas[0] ?? null;
}

/** A opcao de um item num mercado (ou em qualquer um): se o item pede uma embalagem, essa primeiro. */
export function escolherItem(info: InfoItem | undefined, item: Item, mercado: string | null, ordem: Ordem): { o: Opcao | null; semAlvo: boolean } {
  const alvo = lerAlvo(item);
  if (info && alvo) {
    const fixada = info.opcoes.find((o) => o.fixado && (!mercado || o.produto.mercado === mercado) && VALE_PARA_VILA_REAL.has(o.produto.mercado));
    if (fixada) return { o: fixada, semAlvo: false };
    const certas = info.opcoes.filter((o) => (!mercado || o.produto.mercado === mercado) && VALE_PARA_VILA_REAL.has(o.produto.mercado) && bateAlvo(o, alvo));
    if (certas.length) {
      const ord = ordem === "embalagem" ? [...certas].sort((a, b) => a.preco - b.preco) : certas;
      // ovos pequenos (S) so se forem a unica opcao, como no resto da app
      return { o: ord.find((o) => o.seccao !== "S" && o.seccao !== "S/M") ?? ord[0], semAlvo: false };
    }
    return { o: escolher(info, mercado, ordem), semAlvo: true };
  }
  return { o: escolher(info, mercado, ordem), semAlvo: false };
}

/** Outros mercados com o mesmo preco mais barato (pelo criterio escolhido no topo). */
export function empatados(info: InfoItem | undefined, item: Item, ordem: Ordem): Opcao[] {
  const { o: melhor, semAlvo } = escolherItem(info, item, item.mercado, ordem);
  if (!info || !melhor || item.mercado || melhor.fixado) return [];
  const chave = (o: Opcao) => ordem === "medida" && o.porMedida != null && melhor.porMedida != null
    ? Math.round(o.porMedida * 100) : Math.round(custo(o, item.quantidade) * 100);
  if (ordem === "medida" && melhor.porMedida == null) return [];
  const out: Opcao[] = [];
  for (const m of MERCADOS) {
    if (m.id === melhor.produto.mercado || !VALE_PARA_VILA_REAL.has(m.id)) continue;
    const r = escolherItem(info, item, m.id, ordem);
    if (r.o && !r.o.fixado && r.semAlvo === semAlvo && chave(r.o) === chave(melhor)) out.push(r.o);
  }
  return out;
}

// ================================================================ visoes

type Visao = "item" | "rota" | "mercado";

export function PainelPrecos(props: {
  listaId: string; itens: Item[]; onErro: (m: string) => void; onAviso: (m: string) => void;
  onAtualizar: (item: Item, mud: Partial<Item>) => Promise<void>;
  renderLista: (resumo: (item: Item) => React.ReactNode, abrir: (item: Item) => void) => React.ReactNode;
}) {
  const { itens, listaId } = props;
  const { infoPorTermo, pedido, setPedido, recarregar, nomes } = usePrecos(listaId, itens, props.onErro);
  const [visao, setVisao] = useState<Visao>("item");
  const [ordem, setOrdemEstado] = useState<Ordem>(() => {
    try { return localStorage.getItem("ordemPrecos") === "embalagem" ? "embalagem" : "medida"; } catch { return "medida"; }
  });
  const setOrdem = (o: Ordem) => { setOrdemEstado(o); try { localStorage.setItem("ordemPrecos", o); } catch { /* ignora */ } };
  const [abertoId, setAbertoId] = useState<string | null>(null);
  const aberto = abertoId ? itens.find((i) => i.id === abertoId) ?? null : null;
  const setAberto = (i: Item | null) => setAbertoId(i ? i.id : null);
  useVoltar(aberto !== null, () => setAberto(null));
  const porComprar = itens.filter((i) => !i.comprado);

  const atualizarAgora = async () => {
    const { data, error } = await pedirAtualizacao(listaId);
    if (error) {
      let msg = error.message;
      try { const corpo = await (error as { context?: Response }).context?.json(); if (corpo?.erro) msg = corpo.erro; } catch { /* sem corpo */ }
      props.onErro(msg);
      return;
    }
    if (data?.pedido) setPedido(data.pedido);
    props.onAviso(data?.reaproveitado ? "Já há uma atualização desta lista a correr." : "Atualização pedida. Os preços antigos ficam visíveis até chegarem os novos.");
  };

  const aCorrer = pedido && (pedido.estado === "pendente" || pedido.estado === "a_correr") &&
    Date.now() - new Date(pedido.criado_em).getTime() < 90 * 60_000;

  const resumo = (item: Item) => {
    if (item.comprado) return null;
    const info = item.termo_id != null ? infoPorTermo.get(item.termo_id) : undefined;
    if (!info?.termo || info.termo.estado === "pendente") return <span className="preco-linha suave">A procurar preços…</span>;
    if (info.termo.estado === "sem_resultados") return <span className="preco-linha suave">Nenhum produto equivalente encontrado</span>;
    if (info.termo.estado === "erro") return <span className="preco-linha suave">Erro ao procurar (tenta de novo à noite)</span>;
    const { o, semAlvo } = escolherItem(info, item, item.mercado, ordem);
    if (!o) return <span className="preco-linha suave">{item.mercado ? `Sem preço no ${nomeMercado(item.mercado)}` : "Sem preços disponíveis"}</span>;
    const emp = empatados(info, item, ordem);
    const tam = tamanhoEmb(o, item);
    return (
      <span className="preco-linha">
        <b>{eur(custo(o, item.quantidade))}</b> <ChipMercado id={o.produto.mercado} />
        {emp.map((e) => (
          <span key={e.produto.id}> <ChipMercado id={e.produto.mercado} />{tamanhoEmb(e, item) !== tam && <> {tamanhoEmb(e, item)}</>}</span>
        ))}
        {" "}{marcaOuNome(o.produto)}{lerAlvo(item) && !semAlvo ? "" : <> · {tam}</>}
        {semAlvo && <span className="etiqueta aviso-et">sem embalagem de {lerAlvo(item)!.texto}</span>}
        {o.correcao && <span className="etiqueta loja">loja</span>}
        {o.produto.promocao && <span className="etiqueta promo">promo</span>}
        {o.certeza === "baixa" && <span className="etiqueta aviso-et">confirmar</span>}
      </span>
    );
  };

  return (
    <>
      <div className="barra-precos">
        <div className="segmentos" role="tablist">
          <button className={visao === "item" ? "ativo" : ""} onClick={() => setVisao("item")}>Por item</button>
          <button className={visao === "rota" ? "ativo" : ""} onClick={() => setVisao("rota")}>Rota mais barata</button>
          <button className={visao === "mercado" ? "ativo" : ""} onClick={() => setVisao("mercado")}>Um mercado só</button>
        </div>
        <div className="linha-controlos">
        <div className="segmentos pequeno" role="tablist" aria-label="Comparar por">
          <button className={ordem === "medida" ? "ativo" : ""} onClick={() => setOrdem("medida")}>Mais barato por L/kg</button>
          <button className={ordem === "embalagem" ? "ativo" : ""} onClick={() => setOrdem("embalagem")}>Embalagem mais barata</button>
        </div>
        <button className="btn secundario atualizar" onClick={atualizarAgora} disabled={!!aCorrer || porComprar.length === 0}>
          {aCorrer ? `A atualizar ${pedido!.feitos}/${pedido!.total || "…"}` : "↻ Atualizar agora"}
        </button>
        </div>
      </div>
      {pedido?.estado === "erro" && pedido.nota && Date.now() - new Date(pedido.criado_em).getTime() < 6 * 3_600_000 && (
        <div className="erro">A última atualização falhou: {pedido.nota}</div>
      )}

      {visao === "item" && props.renderLista(resumo, setAberto)}
      {visao === "rota" && <VisaoRota itens={porComprar} infoPorTermo={infoPorTermo} onAbrir={setAberto} ordem={ordem} />}
      {visao === "mercado" && <VisaoMercado itens={porComprar} infoPorTermo={infoPorTermo} onAbrir={setAberto} ordem={ordem} />}

      {aberto && (
        <DetalheItem
          item={aberto} listaId={listaId} nomes={nomes} ordem={ordem} setOrdem={setOrdem}
          info={aberto.termo_id != null ? infoPorTermo.get(aberto.termo_id) : undefined}
          onFechar={() => setAberto(null)} onMudou={recarregar} onErro={props.onErro}
          onAtualizar={(mud) => props.onAtualizar(aberto, mud)}
        />
      )}
    </>
  );
}

function VisaoRota({ itens, infoPorTermo, onAbrir, ordem }: { itens: Item[]; infoPorTermo: Map<number, InfoItem>; onAbrir: (i: Item) => void; ordem: Ordem }) {
  const porMercado = new Map<string, { item: Item; o: Opcao }[]>();
  const semPreco: Item[] = [];
  for (const item of itens) {
    const { o } = escolherItem(item.termo_id != null ? infoPorTermo.get(item.termo_id) : undefined, item, item.mercado, ordem);
    if (!o) { semPreco.push(item); continue; }
    const m = o.produto.mercado;
    porMercado.set(m, [...(porMercado.get(m) ?? []), { item, o }]);
  }
  const totalRota = [...porMercado.values()].flat().reduce((s, x) => s + custo(x.o, x.item.quantidade), 0);
  const totais = totaisPorMercado(itens, infoPorTermo, ordem);
  const completo = totais.find((t) => t.faltam.length === 0);
  const grupos = [...porMercado.entries()].sort((a, b) => b[1].length - a[1].length);

  if (itens.length === 0) return <div className="vazio">Nada por comprar.</div>;
  return (
    <>
      <div className="cartao destaque">
        <div className="total-grande">{eur(totalRota)}</div>
        <div>comprando cada item onde sai mais barato, em {porMercado.size} {porMercado.size === 1 ? "mercado" : "mercados"}</div>
        {completo && completo.total - totalRota > 0.005 && (
          <div className="poupanca">Poupa {eur(completo.total - totalRota)} face a comprar tudo no {nomeMercado(completo.mercado)} ({eur(completo.total)})</div>
        )}
        {!completo && <div className="ajuda">Nenhum mercado tem a lista toda, por isso não dá para calcular a poupança face a um só.</div>}
      </div>
      {grupos.map(([m, linhas]) => (
        <section className="secao" key={m}>
          <h2><ChipMercado id={m} /> <span>{eur(linhas.reduce((s, x) => s + custo(x.o, x.item.quantidade), 0))}</span></h2>
          <ul className="itens">
            {linhas.map(({ item, o }) => (
              <li className="item clicavel" key={item.id} onClick={() => onAbrir(item)}>
                <span className="nome">{item.nome}{item.quantidade > 1 && ` ×${item.quantidade}`}
                  <small>{o.produto.nome} · {tamanhoEmb(o, item)}{o.correcao ? " · preço da loja" : ""}</small>
                  {(() => {
                    const emp = empatados(item.termo_id != null ? infoPorTermo.get(item.termo_id) : undefined, item, ordem);
                    return emp.length > 0 && <small className="empate">mesmo preço no {emp.map((e) => nomeMercado(e.produto.mercado)).join(", ")}</small>;
                  })()}</span>
                <b>{eur(custo(o, item.quantidade))}</b>
              </li>
            ))}
          </ul>
        </section>
      ))}
      {semPreco.length > 0 && (
        <section className="secao">
          <h2>Sem preço</h2>
          <ul className="itens">{semPreco.map((i) => <li className="item clicavel" key={i.id} onClick={() => onAbrir(i)}><span className="nome">{i.nome}</span></li>)}</ul>
        </section>
      )}
    </>
  );
}

function totaisPorMercado(itens: Item[], infoPorTermo: Map<number, InfoItem>, ordem: Ordem) {
  return MERCADOS.filter((m) => VALE_PARA_VILA_REAL.has(m.id)).map((m) => {
    let total = 0;
    const faltam: Item[] = [];
    const linhas: { item: Item; o: Opcao }[] = [];
    for (const item of itens) {
      if (item.mercado && item.mercado !== m.id) { faltam.push(item); continue; }
      const { o } = escolherItem(item.termo_id != null ? infoPorTermo.get(item.termo_id) : undefined, item, m.id, ordem);
      if (!o) { faltam.push(item); continue; }
      linhas.push({ item, o });
      total += custo(o, item.quantidade);
    }
    return { mercado: m.id, total, faltam, linhas, algum: linhas.length > 0 };
  }).filter((t) => t.algum).sort((a, b) => a.faltam.length - b.faltam.length || a.total - b.total);
}

function VisaoMercado({ itens, infoPorTermo, onAbrir, ordem }: { itens: Item[]; infoPorTermo: Map<number, InfoItem>; onAbrir: (i: Item) => void; ordem: Ordem }) {
  const totais = totaisPorMercado(itens, infoPorTermo, ordem);
  const [abertos, setAbertos] = useState<Set<string>>(new Set());
  const alternar = (m: string) => setAbertos((a) => { const n = new Set(a); if (n.has(m)) n.delete(m); else n.add(m); return n; });
  if (itens.length === 0) return <div className="vazio">Nada por comprar.</div>;
  if (totais.length === 0) return <div className="vazio">Ainda não há preços para estes itens.</div>;
  const melhor = totais[0];
  return (
    <>
      <p className="ajuda">Total da lista inteira em cada mercado. Os que têm todos os itens aparecem primeiro, do mais barato ao mais caro. Toque num mercado para ver a lista.</p>
      {totais.map((t) => {
        const aberto = abertos.has(t.mercado);
        return (
          <div className={`cartao${t === melhor && t.faltam.length === 0 ? " destaque" : ""}`} key={t.mercado}>
            <div className="linha-mercado clicavel" onClick={() => alternar(t.mercado)} role="button" aria-expanded={aberto}>
              <span><ChipMercado id={t.mercado} /> <span className="seta">{aberto ? "▾" : "▸"}</span></span>
              <span className="total-medio">{eur(t.total)}</span>
            </div>
            {t.faltam.length === 0 ? <div className="ajuda">Tem todos os itens da lista ({t.linhas.length}).</div> : (
              <div className="ajuda">{t.linhas.length} itens com preço · faltam {t.faltam.length}</div>
            )}
            {aberto && (
              <>
                <ul className="itens" style={{ marginTop: 10 }}>
                  {t.linhas.map(({ item, o }) => (
                    <li className="item clicavel" key={item.id} onClick={() => onAbrir(item)}>
                      <span className="nome">{item.nome}{item.quantidade > 1 && ` ×${item.quantidade}`}
                        <small>{o.produto.nome} · {tamanhoEmb(o, item)}{o.correcao ? " · preço da loja" : ""}{o.produto.manual ? " · anotado na loja" : ""}</small></span>
                      <b>{eur(custo(o, item.quantidade))}</b>
                    </li>
                  ))}
                </ul>
                {t.faltam.length > 0 && (
                  <>
                    <p className="ajuda" style={{ margin: "10px 4px 6px" }}>Sem preço neste mercado (toque para anotar um preço visto na loja):</p>
                    <ul className="itens">
                      {t.faltam.map((i) => (
                        <li className="item clicavel" key={i.id} onClick={() => onAbrir(i)}>
                          <span className="nome">{i.nome}{i.mercado && i.mercado !== t.mercado && <small>fixado noutro mercado</small>}</span>
                        </li>
                      ))}
                    </ul>
                  </>
                )}
              </>
            )}
          </div>
        );
      })}
    </>
  );
}

// ================================================================ detalhe de um item

function DetalheItem(props: {
  item: Item; info: InfoItem | undefined; listaId: string; nomes: Map<string, string>;
  ordem: Ordem; setOrdem: (o: Ordem) => void;
  onFechar: () => void; onMudou: () => void; onErro: (m: string) => void;
  onAtualizar: (mud: Partial<Item>) => Promise<void>;
}) {
  const { item, info, ordem, setOrdem } = props;
  const alvo = lerAlvo(item);
  const [corrigir, setCorrigir] = useState<Opcao | null>(null);
  const [anotar, setAnotar] = useState(false);
  useVoltar(corrigir !== null, () => setCorrigir(null));
  useVoltar(anotar, () => setAnotar(false));
  const opcoes = (info?.opcoes ?? []).filter((o) => !item.mercado || o.produto.mercado === item.mercado);
  // grupos: sem embalagem pedida, as seccoes de sempre; com embalagem pedida, essa em destaque
  // e depois um grupo por tamanho (os menores logo abaixo, do mais perto ao mais longe; os maiores no fim)
  type Grupo = { chave: string; titulo: string; linhas: Opcao[]; destaque?: boolean };
  const grupos: Grupo[] = [];
  if (alvo) {
    const certas = opcoes.filter((o) => bateAlvo(o, alvo));
    grupos.push({ chave: "alvo", titulo: `Embalagens de ${alvo.texto}`, linhas: certas, destaque: true });
    const resto = opcoes.filter((o) => !bateAlvo(o, alvo));
    const ref = alvo.total ?? alvo.unidades ?? 0;
    const porTam = new Map<string, Opcao[]>();
    for (const o of resto) {
      const k = tamanhoEmb(o, item);
      porTam.set(k, [...(porTam.get(k) ?? []), o]);
    }
    const ordemTam = (ls: Opcao[]) => { const v = tamanhoValor(ls[0]); return v <= ref ? ref - v : 1e6 + v; };
    [...porTam.entries()].sort((a, b) => ordemTam(a[1]) - ordemTam(b[1]))
      .forEach(([k, ls]) => grupos.push({ chave: k, titulo: `Embalagens de ${k}`, linhas: ls }));
  } else {
    const seccoes = [...new Set(opcoes.map((o) => o.seccao))].sort((a, b) => ORDEM_SECCOES.indexOf(a) - ORDEM_SECCOES.indexOf(b));
    for (const s of seccoes) grupos.push({ chave: s, titulo: nomeSeccao(s), linhas: opcoes.filter((o) => o.seccao === s) });
  }
  const melhorGeral = opcoes.find((o) => o.porMedida != null);
  const medida = rotuloMedida(melhorGeral?.produto.medida ?? null);
  const precoEm = opcoes.map((o) => o.produto.preco_em).filter(Boolean).sort().at(-1) ?? null;

  const escolha = async (o: Opcao | Produto, tipo: "excluir" | "fixar" | "nenhuma") => {
    if (item.termo_id == null) return;
    const pid = "produto" in o ? o.produto.id : o.id;
    let erro;
    if (tipo === "nenhuma") {
      ({ error: erro } = await supabase.from("escolhas").delete()
        .eq("lista_id", props.listaId).eq("termo_id", item.termo_id).eq("produto_id", pid));
    } else {
      if (tipo === "fixar") {   // so um produto fixado por item
        await supabase.from("escolhas").delete().eq("lista_id", props.listaId).eq("termo_id", item.termo_id).eq("tipo", "fixar");
      }
      ({ error: erro } = await supabase.from("escolhas")
        .upsert({ lista_id: props.listaId, termo_id: item.termo_id, produto_id: pid, tipo }));
    }
    if (erro) props.onErro(erro.message); else props.onMudou();
  };

  const apagarManual = async (pid: number) => {
    if (!window.confirm("Apagar este preço anotado? Deixa de aparecer para todos.")) return;
    const { error } = await supabase.rpc("apagar_preco_manual", { p_produto_id: pid });
    if (error) props.onErro(error.message); else props.onMudou();
  };

  const desfazerCorrecao = async (c: { id: number }) => {
    const { error } = await supabase.from("correcoes_loja").delete().eq("id", c.id);
    if (error) props.onErro(error.message); else props.onMudou();
  };

  return (
    <div className="folha-fundo" onClick={props.onFechar}>
      <div className="folha" onClick={(e) => e.stopPropagation()} role="dialog" aria-label={item.nome}>
        <div className="folha-topo">
          <div>
            <h3>{item.nome}</h3>
            <small>{item.mercado ? `Só no ${nomeMercado(item.mercado)} · ` : ""}{precoEm ? `preços lidos ${haQuanto(precoEm)}` : ""}</small>
          </div>
          <button className="apagar" onClick={props.onFechar} aria-label="Fechar">✕</button>
        </div>

        <div className="comprar-em">
          <span>Comprar em:</span>
          <button className={`chip-escolha${!item.mercado ? " ativo" : ""}`} onClick={() => props.onAtualizar({ mercado: null })}>Qualquer</button>
          {MERCADOS.map((m) => (
            <button key={m.id} className={`chip-escolha${item.mercado === m.id ? " ativo" : ""}`}
              onClick={() => props.onAtualizar({ mercado: item.mercado === m.id ? null : m.id })}>
              <ChipMercado id={m.id} />
            </button>
          ))}
        </div>
        {alvo && (
          <p className="ajuda emb-linha">Embalagem pedida: <b>{alvo.texto}</b> · <a onClick={() => props.onAtualizar({ embalagem: null })}>tirar</a></p>
        )}

        <div className="segmentos pequeno" role="tablist" aria-label="Ordenar">
          <button className={ordem === "medida" ? "ativo" : ""} onClick={() => setOrdem("medida")}>Preço por {medida || "L/kg"}</button>
          <button className={ordem === "embalagem" ? "ativo" : ""} onClick={() => setOrdem("embalagem")}>Preço da embalagem</button>
        </div>
        <button className="btn secundario anotar" onClick={() => setAnotar((v) => !v)}>＋ Anotar preço visto na loja</button>
        {anotar && item.termo_id != null && (
          <AnotarPreco termoId={item.termo_id} mercadoInicial={item.mercado ?? "mercadona"} nomeItem={item.nome}
            onFechar={() => setAnotar(false)} onGravado={() => { setAnotar(false); props.onMudou(); }} onErro={props.onErro} />
        )}

        {opcoes.length === 0 && (!info?.termo || info.termo.estado === "pendente") ? (
          <div className="vazio">Ainda a procurar este item nos mercados. Toque em "Atualizar agora" ou espere pela recolha da madrugada.</div>
        ) : opcoes.length === 0 ? (
          <div className="vazio">Nenhum produto equivalente com preço. {info?.termo?.nota}</div>
        ) : (
          <>
            {melhorGeral && (
              <div className="aviso">
                Mais barato por {medida}{grupos.length > 1 ? ", em qualquer embalagem" : ""}: <b>{marcaOuNome(melhorGeral.produto)}</b> {descrEmb(melhorGeral.produto)} no <ChipMercado id={melhorGeral.produto.mercado} />, {eur(melhorGeral.porMedida)}/{medida}.
              </div>
            )}
            {grupos.map((g) => {
              if (g.linhas.length === 0) return (
                <section className="secao destaque-emb" key={g.chave}>
                  <h2>{g.titulo}</h2>
                  <p className="ajuda" style={{ margin: "0 4px 6px" }}>Nenhum mercado tem esta embalagem. Veja os outros tamanhos abaixo.</p>
                </section>
              );
              const linhas = [...g.linhas]
                .sort((a, b) => ordem === "embalagem"
                  ? a.preco - b.preco
                  : (a.porMedida ?? Infinity) - (b.porMedida ?? Infinity) || a.preco - b.preco);
              const melhor = ordem === "embalagem"
                ? Math.min(...linhas.map((o) => o.preco))
                : linhas.find((o) => o.porMedida != null)?.porMedida ?? null;
              return (
                <section className={`secao${g.destaque ? " destaque-emb" : ""}`} key={g.chave}>
                  <h2>{g.titulo}</h2>
                  <p className="ajuda" style={{ margin: "0 4px 6px" }}>
                    {ordem === "embalagem" ? "Ordenado pelo preço da embalagem." : `Ordenado pelo preço por ${medida}.`}
                  </p>
                  <ul className="itens">
                    {linhas.map((o) => {
                      const base = ordem === "embalagem" ? o.preco : o.porMedida;
                      const dif = base != null && melhor ? (base / melhor - 1) * 100 : null;
                      const rotuloSelo = ordem === "embalagem" ? "embalagem" : `por ${medida}`;
                      return (
                        <li className="opcao" key={o.produto.id}>
                          <div className="opcao-topo">
                            <span className={`selo${dif != null && dif < 0.5 ? " melhor" : ""}`}>
                              {dif == null ? "—" : dif < 0.5 ? `🏆 mais barato ${ordem === "embalagem" ? "(embalagem)" : rotuloSelo}` : `+${dif.toFixed(0)}% ${rotuloSelo}`}
                            </span>
                            <b>{ordem === "embalagem" ? eur(o.preco) : `${eur(o.porMedida)}/${medida}`}</b>
                          </div>
                          {o.produto.manual
                            ? <span className="opcao-nome">{o.produto.nome}</span>
                            : <a href={o.produto.url} target="_blank" rel="noreferrer" className="opcao-nome">{o.produto.nome}</a>}
                          <div className="opcao-info">
                            <ChipMercado id={o.produto.mercado} /> {descrEmb(o.produto)} · {ordem === "embalagem"
                              ? <>{eur(o.porMedida)}/{medida}</> : <b>{eur(o.preco)}</b>}
                            {o.correcao && <> <s>{eur(o.produto.preco)}</s></>}
                            {o.produto.promocao && <span className="etiqueta promo">promoção{o.produto.promo_texto ? `: ${o.produto.promo_texto}` : ""}</span>}
                            {o.certeza === "baixa" && <span className="etiqueta aviso-et">confirmar: {o.motivo}</span>}
                            {o.fixado && <span className="etiqueta">📌 fixado</span>}
                          </div>
                          {o.produto.manual && (
                            <div className="opcao-loja">
                              Visto na loja em {o.produto.preco_em ? ddmm(o.produto.preco_em) : "?"}
                              {o.produto.criado_por && props.nomes.get(o.produto.criado_por) ? ` por ${props.nomes.get(o.produto.criado_por)}` : ""}
                              {o.produto.preco_em && Date.now() - new Date(o.produto.preco_em).getTime() > 60 * 86_400_000 && " · preço com mais de 2 meses"}
                              {" · "}<a onClick={() => apagarManual(o.produto.id)}>apagar</a>
                            </div>
                          )}
                          {o.correcao && (
                            <div className="opcao-loja">
                              Visto na loja em {ddmm(o.correcao.visto_em ?? o.correcao.criado_em)}
                              {props.nomes.get(o.correcao.user_id) ? ` por ${props.nomes.get(o.correcao.user_id)}` : ""}
                              {" · "}<a onClick={() => desfazerCorrecao(o.correcao!)}>desfazer</a>
                            </div>
                          )}
                          <div className="opcao-acoes">
                            <button onClick={() => setCorrigir(o)}>Preço diferente na loja</button>
                            {o.fixado ? <button onClick={() => escolha(o, "nenhuma")}>Desafixar</button>
                              : <button onClick={() => escolha(o, "fixar")}>📌 Fixar</button>}
                            <button onClick={() => escolha(o, "excluir")}>✕ Excluir</button>
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                </section>
              );
            })}
          </>
        )}

        {(info?.excluidas.length ?? 0) > 0 && (
          <details className="secao">
            <summary>Excluídos por si ({info!.excluidas.length})</summary>
            <ul className="itens">
              {info!.excluidas.map((p) => (
                <li className="item" key={p.id}>
                  <span className="nome">{p.nome}<small><ChipMercado id={p.mercado} /> {descrEmb(p)}</small></span>
                  <button className="btn secundario" onClick={() => escolha(p, "nenhuma")}>Repor</button>
                </li>
              ))}
            </ul>
          </details>
        )}

        {corrigir && (
          <CorrigirPreco opcao={corrigir} onFechar={() => setCorrigir(null)}
            onGravado={() => { setCorrigir(null); props.onMudou(); }} onErro={props.onErro} />
        )}
      </div>
    </div>
  );
}

function CorrigirPreco(props: { opcao: Opcao; onFechar: () => void; onGravado: () => void; onErro: (m: string) => void }) {
  const p = props.opcao.produto;
  const [texto, setTexto] = useState("");
  const [visto, setVisto] = useState(hojeISO());
  const gravar = async (e: React.FormEvent) => {
    e.preventDefault();
    const v = Number(texto.replace(",", ".").replace(/[^\d.]/g, ""));
    if (!v || v <= 0 || v > 999) { props.onErro("Esse preço não parece válido."); return; }
    if (p.preco && Math.abs(v / Number(p.preco) - 1) > 0.5 &&
      !window.confirm(`${eur(v)} é muito diferente do preço do site (${eur(p.preco)}). Confirma que é o preço da embalagem inteira?`)) return;
    const { error } = await supabase.from("correcoes_loja").insert({ produto_id: p.id, preco: v, preco_site: p.preco, visto_em: visto });
    if (error) props.onErro(error.message); else props.onGravado();
  };
  return (
    <form className="cartao" onSubmit={gravar} style={{ marginTop: 12 }}>
      <b>Preço na loja: {p.nome}</b>
      <p className="ajuda">{nomeMercado(p.mercado)} · {descrEmb(p)} · no site: {eur(p.preco)}. O valor fica visível para todos e deixa de valer quando o site mudar o preço.</p>
      <div className="adicionar" style={{ border: 0, padding: 0 }}>
        <div className="linha">
          <input type="text" inputMode="decimal" autoFocus value={texto} onChange={(e) => setTexto(e.target.value)} placeholder="Ex.: 1,29" aria-label="Preço visto na loja" />
          <input type="date" value={visto} max={hojeISO()} onChange={(e) => setVisto(e.target.value)} aria-label="Visto em" style={{ flex: "0 0 auto", width: 150 }} />
          <button className="btn" type="submit">Gravar</button>
          <button className="btn secundario" type="button" onClick={props.onFechar}>Cancelar</button>
        </div>
      </div>
    </form>
  );
}

function AnotarPreco(props: {
  termoId: number; mercadoInicial: string; nomeItem: string;
  onFechar: () => void; onGravado: () => void; onErro: (m: string) => void;
}) {
  const [mercado, setMercado] = useState(props.mercadoInicial);
  const [nome, setNome] = useState("");
  const [qtd, setQtd] = useState("1");
  const [medida, setMedida] = useState<"L" | "ml" | "kg" | "g" | "un">("L");
  const [pack, setPack] = useState("1");
  const [preco, setPreco] = useState("");
  const [visto, setVisto] = useState(hojeISO());
  const num = (t: string) => Number(t.replace(",", ".").replace(/[^\d.]/g, ""));

  const gravar = async (e: React.FormEvent) => {
    e.preventDefault();
    const q = num(qtd), n = Math.max(1, Math.round(num(pack) || 1)), v = num(preco);
    if (!nome.trim()) { props.onErro("Escreva o nome do produto, como aparece na loja."); return; }
    if (!q || q <= 0) { props.onErro("Indique a quantidade da embalagem (ex.: 1 L, 500 g, 12 ovos)."); return; }
    if (!v || v <= 0 || v > 999) { props.onErro("Esse preço não parece válido."); return; }
    let unidades = n, qtdUnidade = q, med: "L" | "kg" | "un" = "L";
    if (medida === "ml") { qtdUnidade = q / 1000; med = "L"; }
    else if (medida === "g") { qtdUnidade = q / 1000; med = "kg"; }
    else if (medida === "kg") med = "kg";
    else if (medida === "un") { unidades = Math.round(q) * n; qtdUnidade = 1; med = "un"; }
    const { error } = await supabase.rpc("adicionar_preco_manual", {
      p_termo_id: props.termoId, p_mercado: mercado, p_nome: nome.trim(),
      p_unidades: unidades, p_qtd_unidade: qtdUnidade, p_medida: med, p_preco: v, p_visto_em: visto,
    });
    if (error) props.onErro(error.message); else props.onGravado();
  };

  return (
    <form className="cartao" onSubmit={gravar} style={{ margin: "10px 0" }}>
      <b>Anotar preço: {props.nomeItem}</b>
      <p className="ajuda">Para produtos sem preço no site, como os do Mercadona. Fica visível para todos e entra nas contas.</p>
      <div className="form-grelha">
        <label>Mercado
          <select value={mercado} onChange={(e) => setMercado(e.target.value)}>
            {MERCADOS.map((m) => <option key={m.id} value={m.id}>{m.nome}</option>)}
          </select>
        </label>
        <label>Produto
          <input type="text" value={nome} onChange={(e) => setNome(e.target.value)} placeholder="Ex.: Leite meio-gordo Hacendado" />
        </label>
        <div className="form-linha">
          <label>Quantidade
            <input type="text" inputMode="decimal" value={qtd} onChange={(e) => setQtd(e.target.value)} />
          </label>
          <label>Medida
            <select value={medida} onChange={(e) => setMedida(e.target.value as typeof medida)}>
              <option value="L">litros</option><option value="ml">ml</option>
              <option value="kg">kg</option><option value="g">gramas</option>
              <option value="un">unidades</option>
            </select>
          </label>
          <label>No pack
            <input type="text" inputMode="numeric" value={pack} onChange={(e) => setPack(e.target.value)} />
          </label>
        </div>
        <p className="ajuda" style={{ margin: 0 }}>Ex.: pack de 6 de 1 L → quantidade 1, litros, no pack 6. Caixa de 12 ovos → quantidade 12, unidades, no pack 1.</p>
        <div className="form-linha">
          <label>Preço da embalagem (€)
            <input type="text" inputMode="decimal" value={preco} onChange={(e) => setPreco(e.target.value)} placeholder="Ex.: 4,74" />
          </label>
          <label>Visto em
            <input type="date" value={visto} max={hojeISO()} onChange={(e) => setVisto(e.target.value)} />
          </label>
        </div>
      </div>
      <div className="linha" style={{ display: "flex", gap: 8, marginTop: 10 }}>
        <button className="btn" type="submit">Gravar</button>
        <button className="btn secundario" type="button" onClick={props.onFechar}>Cancelar</button>
      </div>
    </form>
  );
}
