"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { Session } from "@supabase/supabase-js";
import {
  supabase, MERCADOS, nomeMercado,
  type Favorito, type Item, type Lista, type MercadoId, type Perfil,
} from "@/lib/supabase";
import { PainelPrecos, ChipMercado, ehErroDeRede, pedirAtualizacao } from "./precos";
import { useVoltar } from "./voltar";

type Aba = "lista" | "favoritos" | "partilha";

const semAcento = (t: string) => t.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim();

const chaveFav = (nome: string, mercado: string | null) => `${nome.trim().toLowerCase()}|${mercado ?? ""}`;

const UNID: Record<string, [string, number]> = {
  kg: ["kg", 1], quilo: ["kg", 1], quilos: ["kg", 1], kilo: ["kg", 1], kilos: ["kg", 1],
  g: ["kg", 0.001], gr: ["kg", 0.001], grs: ["kg", 0.001], grama: ["kg", 0.001], gramas: ["kg", 0.001],
  l: ["L", 1], lt: ["L", 1], lts: ["L", 1], litro: ["L", 1], litros: ["L", 1], ml: ["L", 0.001], cl: ["L", 0.01],
};
const RE_TAM = new RegExp(`(^|\\s)(\\d+(?:[.,]\\d+)?|um|uma|meio|meia)\\s*(${Object.keys(UNID).sort((x, y) => y.length - x.length).join("|")})(?=\\s|$)`, "i");
const fmtNum = (n: number) => `${Math.round(n * 1000) / 1000}`.replace(".", ",");
/** "Ovos 24" -> ("Ovos", "24 un"); "Esparguete 1 kg" -> ("Esparguete", "1 kg"); "Leite 1 L 6" -> ("Leite", "6 x 1 L").
 *  O tamanho nao faz parte do nome do item: fica como embalagem em destaque. */
function separarEmbalagem(texto: string): { nome: string; embalagem: string | null } {
  let t = ` ${texto.trim()} `;
  let qtd = "";
  const m = t.match(RE_TAM);
  if (m && m.index != null) {
    const palavra: Record<string, number> = { um: 1, uma: 1, meio: 0.5, meia: 0.5 };
    const n = palavra[m[2].toLowerCase()] ?? Number(m[2].replace(",", "."));
    const [medida, fator] = UNID[m[3].toLowerCase()];
    const valor = n * fator;
    qtd = medida === "kg" ? (valor < 1 ? `${fmtNum(valor * 1000)} g` : `${fmtNum(valor)} kg`)
      : (valor < 1 ? `${fmtNum(valor * 1000)} ml` : `${fmtNum(valor)} L`);
    t = t.slice(0, m.index) + " " + t.slice(m.index + m[0].length);
  }
  let un = "";
  const ps = t.trim().split(/\s+/).filter(Boolean);
  const i = ps.findIndex((w, k) => /^\d{1,3}$/.test(w) && (k === ps.length - 1 || k === 0) && ps.length > 1);
  if (i >= 0) { un = ps[i]; ps.splice(i, 1); }
  const nome = ps.join(" ").replace(/\s+(de|do|da)$/i, "");
  const embalagem = un && qtd ? `${un} x ${qtd}` : un ? `${un} un` : qtd || null;
  return { nome: nome || texto.trim(), embalagem };
}

const ehOvoNome = (n: string) => /^\s*ovo/i.test(n);

function guardar(chave: string, valor: string) {
  try { localStorage.setItem(chave, valor); } catch { /* modo privado: ignora */ }
}
function ler(chave: string) {
  try { return localStorage.getItem(chave); } catch { return null; }
}

export default function Pagina() {
  const [sessao, setSessao] = useState<Session | null>(null);
  const [aCarregar, setACarregar] = useState(true);

  useEffect(() => {
    supabase.auth.getSession().then(({ data }) => { setSessao(data.session); setACarregar(false); });
    const { data } = supabase.auth.onAuthStateChange((_e, s) => setSessao(s));
    return () => data.subscription.unsubscribe();
  }, []);

  if (aCarregar) return <div className="entrar"><p>A carregar…</p></div>;
  if (!sessao) return <Entrar />;
  return <App sessao={sessao} />;
}

function Entrar() {
  const [erro, setErro] = useState("");
  const entrar = async () => {
    const { error } = await supabase.auth.signInWithOAuth({
      provider: "google",
      options: { redirectTo: window.location.origin },
    });
    if (error) setErro(error.message);
  };
  return (
    <main className="entrar">
      <div>
        <img src="/icon.svg" alt="" width={72} height={72} />
        <h1>Lista de compras</h1>
        <p>A lista da casa, partilhada em tempo real.</p>
        {erro && <div className="erro">{erro}</div>}
        <button className="google" onClick={entrar}>
          <svg width="20" height="20" viewBox="0 0 48 48" aria-hidden><path fill="#FFC107" d="M43.6 20.5H42V20H24v8h11.3C33.7 32.7 29.2 36 24 36c-6.6 0-12-5.4-12-12s5.4-12 12-12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 12.9 4 4 12.9 4 24s8.9 20 20 20 20-8.9 20-20c0-1.3-.1-2.4-.4-3.5z"/><path fill="#FF3D00" d="m6.3 14.7 6.6 4.8C14.7 15.1 19 12 24 12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 16.3 4 9.7 8.3 6.3 14.7z"/><path fill="#4CAF50" d="M24 44c5.2 0 9.9-2 13.4-5.2l-6.2-5.2C29.2 35.1 26.7 36 24 36c-5.2 0-9.6-3.3-11.3-7.9l-6.5 5C9.5 39.6 16.2 44 24 44z"/><path fill="#1976D2" d="M43.6 20.5H42V20H24v8h11.3c-.8 2.2-2.2 4.2-4.1 5.6l6.2 5.2C37 39.2 44 34 44 24c0-1.3-.1-2.4-.4-3.5z"/></svg>
          Entrar com Google
        </button>
      </div>
    </main>
  );
}

function App({ sessao }: { sessao: Session }) {
  const eu = sessao.user;
  const [aba, setAba] = useState<Aba>("lista");
  useVoltar(aba !== "lista", () => setAba("lista"));
  const [listas, setListas] = useState<Lista[]>([]);
  const [listaId, setListaId] = useState<string | null>(null);
  const [itens, setItens] = useState<Item[]>([]);
  const [favoritos, setFavoritos] = useState<Favorito[]>([]);
  const [erro, setErro] = useState("");
  const [aviso, setAviso] = useState("");

  const falhou = (e: { message: string } | null) => { if (e) setErro(e.message); return !!e; };

  // ------------------------------------------------------------ listas
  const carregarListas = useCallback(async () => {
    const { data, error } = await supabase.from("listas").select("id,nome,dono").order("criada_em");
    if (falhou(error)) return;
    let ls = (data ?? []) as Lista[];
    if (ls.length === 0) {
      const { data: nova, error: e2 } = await supabase.from("listas").insert({ nome: "Lista de compras" }).select("id,nome,dono").single();
      if (falhou(e2)) return;
      ls = [nova as Lista];
    }
    setListas(ls);
    setListaId((atual) => {
      const guardada = ler("listaAtual");
      if (atual && ls.some((l) => l.id === atual)) return atual;
      if (guardada && ls.some((l) => l.id === guardada)) return guardada;
      return ls[0].id;
    });
  }, []);

  useEffect(() => {
    (async () => {
      const { data: n } = await supabase.rpc("aceitar_convites");
      if (typeof n === "number" && n > 0) setAviso(n === 1 ? "Entrou numa lista partilhada consigo." : `Entrou em ${n} listas partilhadas consigo.`);
      await carregarListas();
      const { data } = await supabase.from("favoritos").select("id,nome,mercado").order("nome");
      setFavoritos((data ?? []) as Favorito[]);
    })();
  }, [carregarListas]);

  useEffect(() => { if (listaId) guardar("listaAtual", listaId); }, [listaId]);

  // ------------------------------------------------------------ itens + tempo real
  const carregarItens = useCallback(async (id: string) => {
    const { data, error } = await supabase.from("itens_lista").select("*").eq("lista_id", id).order("criado_em");
    if (!falhou(error)) setItens((data ?? []) as Item[]);
  }, []);

  useEffect(() => {
    if (!listaId) return;
    setItens([]);
    carregarItens(listaId);
    const canal = supabase
      .channel(`lista-${listaId}`)
      .on("postgres_changes", { event: "INSERT", schema: "public", table: "itens_lista", filter: `lista_id=eq.${listaId}` },
        (p) => setItens((xs) => xs.some((x) => x.id === (p.new as Item).id) ? xs : [...xs, p.new as Item]))
      .on("postgres_changes", { event: "UPDATE", schema: "public", table: "itens_lista", filter: `lista_id=eq.${listaId}` },
        (p) => setItens((xs) => xs.map((x) => (x.id === (p.new as Item).id ? (p.new as Item) : x))))
      .on("postgres_changes", { event: "DELETE", schema: "public", table: "itens_lista" },
        (p) => setItens((xs) => xs.filter((x) => x.id !== (p.old as { id: string }).id)))
      .subscribe();
    // no telemovel a ligacao em tempo real pode cair em segundo plano: ao voltar, recarrega
    const aoVoltar = () => { if (document.visibilityState === "visible") { carregarItens(listaId); carregarListas(); } };
    document.addEventListener("visibilitychange", aoVoltar);
    return () => { supabase.removeChannel(canal); document.removeEventListener("visibilitychange", aoVoltar); };
  }, [listaId, carregarItens, carregarListas]);

  // ------------------------------------------------------------ acoes nos itens
  const adicionar = async (nomeEscrito: string, mercado: MercadoId | null) => {
    // o tamanho escrito ("Ovos 24", "Esparguete 1 kg") fica como embalagem em destaque; o item e "Ovos", "Esparguete"
    const { nome: n, embalagem } = separarEmbalagem(nomeEscrito);
    if (!n || !listaId) return;
    const igual = itens.find((x) => x.nome.toLowerCase() === n.toLowerCase() && x.mercado === mercado);
    if (igual) {
      // ja esta na lista: se estava comprado, volta a ficar por comprar; senao soma 1; o tamanho pedido passa a ser o novo
      const mud: Partial<Item> = igual.comprado ? { comprado: false } : { quantidade: Math.min(99, igual.quantidade + 1) };
      if (embalagem) mud.embalagem = embalagem;
      await atualizar(igual, mud);
      return;
    }
    const { data, error } = await supabase.from("itens_lista")
      .insert({ lista_id: listaId, nome: n, mercado, quantidade: 1, embalagem }).select("*").single();
    if (!falhou(error) && data) {
      setItens((xs) => xs.some((x) => x.id === data.id) ? xs : [...xs, data as Item]);
      // item que ainda ninguem procurou: pede ja a procura de precos, sem esperar pela noite
      const termoId = (data as Item).termo_id;
      if (termoId != null) {
        const { data: t } = await supabase.from("termos").select("estado").eq("id", termoId).maybeSingle();
        if (t?.estado === "pendente") {
          const { error: e2 } = await pedirAtualizacao(listaId);
          if (!e2) setAviso(`A procurar preços de "${n}". Leva uns minutos.`);
        }
      }
    }
  };

  const atualizar = async (item: Item, mud: Partial<Item>) => {
    setItens((xs) => xs.map((x) => (x.id === item.id ? { ...x, ...mud } : x)));
    const { error } = await supabase.from("itens_lista").update(mud).eq("id", item.id);
    if (falhou(error)) setItens((xs) => xs.map((x) => (x.id === item.id ? item : x)));
  };

  const apagar = async (item: Item) => {
    setItens((xs) => xs.filter((x) => x.id !== item.id));
    const { error } = await supabase.from("itens_lista").delete().eq("id", item.id);
    if (falhou(error)) setItens((xs) => [...xs, item]);
  };

  const limparComprados = async () => {
    if (!listaId) return;
    const ids = itens.filter((x) => x.comprado).map((x) => x.id);
    setItens((xs) => xs.filter((x) => !x.comprado));
    const { error } = await supabase.from("itens_lista").delete().in("id", ids);
    if (falhou(error)) carregarItens(listaId);
  };

  // ------------------------------------------------------------ favoritos
  const favPorChave = useMemo(() => new Map(favoritos.map((f) => [chaveFav(f.nome, f.mercado), f])), [favoritos]);

  const alternarFavorito = async (nome: string, mercado: MercadoId | null) => {
    const existente = favPorChave.get(chaveFav(nome, mercado));
    if (existente) {
      setFavoritos((fs) => fs.filter((f) => f.id !== existente.id));
      const { error } = await supabase.from("favoritos").delete().eq("id", existente.id);
      if (falhou(error)) setFavoritos((fs) => [...fs, existente]);
    } else {
      const { data, error } = await supabase.from("favoritos").insert({ nome: nome.trim(), mercado }).select("id,nome,mercado").single();
      if (!falhou(error) && data) setFavoritos((fs) => [...fs, data as Favorito].sort((a, b) => a.nome.localeCompare(b.nome)));
    }
  };

  const lista = listas.find((l) => l.id === listaId) ?? null;
  const fotoEu = (eu.user_metadata?.avatar_url as string | undefined) ?? null;

  return (
    <div className="app">
      <header className="topo">
        <select value={listaId ?? ""} onChange={(e) => setListaId(e.target.value)} aria-label="Lista">
          {listas.map((l) => <option key={l.id} value={l.id}>{l.nome}</option>)}
        </select>
        {fotoEu ? <img className="foto" src={fotoEu} alt="" referrerPolicy="no-referrer" /> : null}
      </header>

      <main className="conteudo">
        {aviso && <div className="aviso" onClick={() => setAviso("")}>{aviso}</div>}
        {erro && <div className="erro" onClick={() => setErro("")}>
          {ehErroDeRede(erro) ? "Sem ligação à internet. Tente de novo daqui a pouco." : `Algo correu mal: ${erro}`} (toque para fechar)</div>}

        {aba === "lista" && listaId && (
          <PainelPrecos
            listaId={listaId} itens={itens} onErro={setErro} onAviso={setAviso} onAtualizar={atualizar}
            renderLista={(resumo, abrir) => (
              <AbaLista
                itens={itens} favoritos={favoritos} favPorChave={favPorChave}
                onAdicionar={adicionar} onAtualizar={atualizar} onApagar={apagar}
                onLimpar={limparComprados} onFavorito={alternarFavorito}
                resumo={resumo} abrir={abrir}
              />
            )}
          />
        )}
        {aba === "favoritos" && (
          <AbaFavoritos
            favoritos={favoritos} itens={itens}
            onAdicionar={adicionar} onRemover={(f) => alternarFavorito(f.nome, f.mercado)}
            onCriar={(nome, mercado) => alternarFavorito(nome, mercado)}
          />
        )}
        {aba === "partilha" && lista && (
          <AbaPartilha
            lista={lista} euId={eu.id} euEmail={eu.email ?? ""}
            onErro={setErro} onAviso={setAviso}
            onListasMudaram={async (novaId) => { await carregarListas(); if (novaId) setListaId(novaId); }}
          />
        )}
      </main>

      <nav className="abas">
        <div>
          <button className={aba === "lista" ? "ativa" : ""} onClick={() => setAba("lista")}><span>🛒</span>Lista</button>
          <button className={aba === "favoritos" ? "ativa" : ""} onClick={() => setAba("favoritos")}><span>★</span>Favoritos</button>
          <button className={aba === "partilha" ? "ativa" : ""} onClick={() => setAba("partilha")}><span>👥</span>Listas e partilha</button>
        </div>
      </nav>
    </div>
  );
}

// ================================================================ aba Lista

function AbaLista(props: {
  itens: Item[]; favoritos: Favorito[]; favPorChave: Map<string, Favorito>;
  onAdicionar: (nome: string, mercado: MercadoId | null) => Promise<void>;
  onAtualizar: (item: Item, mud: Partial<Item>) => Promise<void>;
  onApagar: (item: Item) => Promise<void>;
  onLimpar: () => Promise<void>;
  onFavorito: (nome: string, mercado: MercadoId | null) => Promise<void>;
  resumo?: (item: Item) => React.ReactNode;
  abrir?: (item: Item) => void;
}) {
  const { itens, favoritos, favPorChave } = props;
  const [texto, setTexto] = useState("");
  const mercado = "" as MercadoId | "";   // o mercado escolhe-se no detalhe do item ("Comprar em")
  const [cadastro, setCadastro] = useState<{ nome: string; estado: string }[]>([]);
  const campo = useRef<HTMLInputElement>(null);

  // nomes ja cadastrados (itens habituais e tudo o que alguem ja pos numa lista), para sugerir enquanto escreve
  useEffect(() => {
    supabase.from("termos").select("nome,estado").order("nome").limit(3000)
      .then(({ data }) => setCadastro((data ?? []) as { nome: string; estado: string }[]));
  }, []);

  const porComprar = itens.filter((x) => !x.comprado);
  const comprados = itens.filter((x) => x.comprado);
  const naLista = new Set(porComprar.map((x) => chaveFav(x.nome, x.mercado)));
  const t = texto.trim().toLowerCase();
  const sugestoes = favoritos
    .filter((f) => !naLista.has(chaveFav(f.nome, f.mercado)))
    .filter((f) => !t || semAcento(f.nome).includes(semAcento(t)))
    .slice(0, 12);
  const ta = semAcento(t);
  const jaSugeridos = new Set(sugestoes.map((f) => semAcento(f.nome)));
  const doCadastro = ta.length < 2 ? [] : cadastro
    .filter((c) => semAcento(c.nome).includes(ta))
    .filter((c) => !jaSugeridos.has(semAcento(c.nome)) && !naLista.has(chaveFav(c.nome, mercado || null)))
    .sort((a, b) => Number(!semAcento(a.nome).startsWith(ta)) - Number(!semAcento(b.nome).startsWith(ta))
      || Number(a.estado !== "pronto") - Number(b.estado !== "pronto") || a.nome.localeCompare(b.nome))
    .slice(0, 8);

  const enviar = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!texto.trim()) return;
    await props.onAdicionar(texto, mercado || null);
    setTexto("");
    campo.current?.focus();
  };

  const linha = (x: Item) => {
    const fav = favPorChave.has(chaveFav(x.nome, x.mercado));
    return (
      <li key={x.id} className={`item${x.comprado ? " feito" : ""}`}>
        <input type="checkbox" checked={x.comprado} onChange={() => props.onAtualizar(x, { comprado: !x.comprado })} aria-label={`Comprado: ${x.nome}`} />
        <span className="nome" onClick={() => props.abrir?.(x)} role={props.abrir ? "button" : undefined}>
          {x.nome}{x.embalagem && <small className="emb-pedida"> {x.embalagem.replace(" un", ehOvoNome(x.nome) ? " ovos" : " un")}</small>}{x.mercado && <> <ChipMercado id={x.mercado} /></>}
          {props.resumo?.(x)}
        </span>
        {!x.comprado && (
          <span className="qtd">
            <button onClick={() => x.quantidade > 1 ? props.onAtualizar(x, { quantidade: x.quantidade - 1 }) : props.onApagar(x)} aria-label="Menos">−</button>
            <span>{x.quantidade}</span>
            <button onClick={() => props.onAtualizar(x, { quantidade: Math.min(99, x.quantidade + 1) })} aria-label="Mais">+</button>
          </span>
        )}
        <button className={`estrela${fav ? " ativa" : ""}`} onClick={() => props.onFavorito(x.nome, x.mercado)} aria-label={fav ? "Tirar dos favoritos" : "Pôr nos favoritos"}>{fav ? "★" : "☆"}</button>
        {x.comprado && <button className="apagar" onClick={() => props.onApagar(x)} aria-label="Apagar">✕</button>}
      </li>
    );
  };

  return (
    <>
      <form className="adicionar" onSubmit={enviar}>
        <div className="linha">
          <input ref={campo} type="text" value={texto} onChange={(e) => setTexto(e.target.value)} placeholder="Ex.: leite meio-gordo" enterKeyHint="done" aria-label="Novo item" />
          <button className="btn" type="submit" disabled={!texto.trim()}>Adicionar</button>
        </div>
        {doCadastro.length > 0 && (
          <div className="sugestoes-cadastro">
            {doCadastro.map((c) => (
              <button type="button" key={c.nome} onClick={async () => { await props.onAdicionar(c.nome, mercado || null); setTexto(""); campo.current?.focus(); }}>
                <span>{c.nome}</span>
                <small>{c.estado === "pronto" ? "com preços" : "à procura de preços"}</small>
              </button>
            ))}
          </div>
        )}
        {sugestoes.length > 0 && (
          <div className="sugestoes">
            {sugestoes.map((f) => (
              <button type="button" key={f.id} className="chip" onClick={() => props.onAdicionar(f.nome, f.mercado)}>
                ★ {f.nome}{f.mercado ? ` · ${nomeMercado(f.mercado)}` : ""}
              </button>
            ))}
          </div>
        )}
      </form>

      <section className="secao">
        <h2>Por comprar ({porComprar.length})</h2>
        {porComprar.length ? <ul className="itens">{porComprar.map(linha)}</ul>
          : <div className="vazio">A lista está vazia. Escreva um item acima ou toque num favorito.</div>}
      </section>

      {comprados.length > 0 && (
        <section className="secao">
          <h2>Comprados ({comprados.length}) <button onClick={props.onLimpar}>Limpar comprados</button></h2>
          <ul className="itens">{comprados.map(linha)}</ul>
        </section>
      )}
    </>
  );
}

// ================================================================ aba Favoritos

function AbaFavoritos(props: {
  favoritos: Favorito[]; itens: Item[];
  onAdicionar: (nome: string, mercado: MercadoId | null) => Promise<void>;
  onRemover: (f: Favorito) => Promise<void>;
  onCriar: (nome: string, mercado: MercadoId | null) => Promise<void>;
}) {
  const [nome, setNome] = useState("");
  const [mercado, setMercado] = useState<MercadoId | "">("");
  const naLista = new Set(props.itens.filter((x) => !x.comprado).map((x) => chaveFav(x.nome, x.mercado)));

  const grupos: { titulo: string; ajuda: string; itens: Favorito[] }[] = [
    { titulo: "Gerais", ajuda: "Comparados em todos os mercados.", itens: props.favoritos.filter((f) => !f.mercado) },
    ...MERCADOS.map((m) => ({
      titulo: m.nome, ajuda: `Ficam fixos no ${m.nome}.`,
      itens: props.favoritos.filter((f) => f.mercado === m.id),
    })),
  ].filter((g) => g.itens.length > 0);

  const adicionarTodos = async (fs: Favorito[]) => {
    for (const f of fs) if (!naLista.has(chaveFav(f.nome, f.mercado))) await props.onAdicionar(f.nome, f.mercado);
  };

  return (
    <>
      <form className="adicionar" onSubmit={async (e) => {
        e.preventDefault();
        if (!nome.trim()) return;
        await props.onCriar(nome, mercado || null);
        setNome("");
      }}>
        <div className="linha">
          <input type="text" value={nome} onChange={(e) => setNome(e.target.value)} placeholder="Novo favorito" aria-label="Novo favorito" />
          <button className="btn" type="submit" disabled={!nome.trim()}>Guardar</button>
        </div>
        <div className="linha">
          <select value={mercado} onChange={(e) => setMercado(e.target.value as MercadoId | "")} aria-label="Mercado do favorito">
            <option value="">Geral (qualquer mercado)</option>
            {MERCADOS.map((m) => <option key={m.id} value={m.id}>Só no {m.nome} (ex.: marca própria)</option>)}
          </select>
        </div>
      </form>

      {grupos.length === 0 && (
        <div className="vazio">Ainda não tem favoritos. Toque na ☆ de um item da lista, ou crie um acima.</div>
      )}

      {grupos.map((g) => {
        const faltam = g.itens.filter((f) => !naLista.has(chaveFav(f.nome, f.mercado)));
        return (
          <section className="secao" key={g.titulo}>
            <h2>
              {g.titulo}
              {faltam.length > 0 && <button onClick={() => adicionarTodos(g.itens)}>Adicionar todos ({faltam.length})</button>}
            </h2>
            <ul className="itens">
              {g.itens.map((f) => {
                const ja = naLista.has(chaveFav(f.nome, f.mercado));
                return (
                  <li key={f.id} className="item">
                    <span className="nome">{f.nome}</span>
                    <button className="btn secundario" disabled={ja} onClick={() => props.onAdicionar(f.nome, f.mercado)}>
                      {ja ? "Na lista" : "+ Lista"}
                    </button>
                    <button className="estrela ativa" onClick={() => props.onRemover(f)} aria-label="Tirar dos favoritos">★</button>
                  </li>
                );
              })}
            </ul>
            <p className="ajuda">{g.ajuda}</p>
          </section>
        );
      })}
    </>
  );
}

// ================================================================ aba Listas e partilha

function AbaPartilha(props: {
  lista: Lista; euId: string; euEmail: string;
  onErro: (m: string) => void; onAviso: (m: string) => void;
  onListasMudaram: (novaId?: string) => Promise<void>;
}) {
  const { lista } = props;
  const souDono = lista.dono === props.euId;
  const [membros, setMembros] = useState<Perfil[]>([]);
  const [convites, setConvites] = useState<{ id: string; email: string }[]>([]);
  const [email, setEmail] = useState("");
  const [novaLista, setNovaLista] = useState("");
  const [nome, setNome] = useState(lista.nome);

  const carregar = useCallback(async () => {
    const { data: ms } = await supabase.from("membros_lista").select("user_id").eq("lista_id", lista.id);
    const ids = (ms ?? []).map((m) => m.user_id as string);
    const { data: ps } = ids.length ? await supabase.from("perfis").select("id,nome,email,foto").in("id", ids) : { data: [] };
    setMembros((ps ?? []) as Perfil[]);
    const { data: cs } = await supabase.from("convites").select("id,email").eq("lista_id", lista.id).order("criado_em");
    setConvites((cs ?? []) as { id: string; email: string }[]);
  }, [lista.id]);

  useEffect(() => { setNome(lista.nome); carregar(); }, [lista.id, lista.nome, carregar]);

  const convidar = async (e: React.FormEvent) => {
    e.preventDefault();
    const em = email.trim().toLowerCase();
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(em)) { props.onErro("Esse email não parece válido."); return; }
    if (membros.some((m) => m.email?.toLowerCase() === em)) { props.onAviso("Essa pessoa já está nesta lista."); return; }
    const { error } = await supabase.from("convites").insert({ lista_id: lista.id, email: em });
    if (error && !error.message.includes("duplicate")) { props.onErro(error.message); return; }
    setEmail("");
    props.onAviso(`Convite guardado. Quando ${em} entrar na app com essa conta Google, a lista aparece automaticamente.`);
    carregar();
  };

  const cancelarConvite = async (id: string) => {
    await supabase.from("convites").delete().eq("id", id);
    carregar();
  };

  const renomear = async () => {
    const n = nome.trim();
    if (!n || n === lista.nome) return;
    const { error } = await supabase.from("listas").update({ nome: n }).eq("id", lista.id);
    if (error) props.onErro(error.message); else props.onListasMudaram();
  };

  const criarLista = async (e: React.FormEvent) => {
    e.preventDefault();
    const n = novaLista.trim();
    if (!n) return;
    const { data, error } = await supabase.from("listas").insert({ nome: n }).select("id").single();
    if (error) { props.onErro(error.message); return; }
    setNovaLista("");
    await props.onListasMudaram(data.id);
  };

  const sairOuApagar = async () => {
    const msg = souDono
      ? `Apagar a lista "${lista.nome}" e todos os itens, para todas as pessoas? Não dá para desfazer.`
      : `Sair da lista "${lista.nome}"? Deixa de a ver até ser convidada de novo.`;
    if (!window.confirm(msg)) return;
    const { error } = souDono
      ? await supabase.from("listas").delete().eq("id", lista.id)
      : await supabase.from("membros_lista").delete().eq("lista_id", lista.id).eq("user_id", props.euId);
    if (error) props.onErro(error.message); else props.onListasMudaram();
  };

  return (
    <>
      <div className="cartao">
        <h3 style={{ marginTop: 0 }}>Quem vê esta lista</h3>
        {membros.map((m) => (
          <div className="membro" key={m.id}>
            {m.foto ? <img src={m.foto} alt="" referrerPolicy="no-referrer" /> : <span className="sem-foto">{(m.nome ?? "?")[0]}</span>}
            <div className="quem">{m.nome ?? m.email}{m.id === props.euId && " (eu)"}{m.id === lista.dono && " · dona/o"}<small>{m.email}</small></div>
          </div>
        ))}
        {convites.map((c) => (
          <div className="membro" key={c.id}>
            <span className="sem-foto">✉</span>
            <div className="quem">{c.email}<small>Convite à espera do primeiro login</small></div>
            <button className="btn perigo" onClick={() => cancelarConvite(c.id)}>Cancelar</button>
          </div>
        ))}
        <form onSubmit={convidar} className="adicionar" style={{ marginTop: 10 }}>
          <div className="linha">
            <input type="text" inputMode="email" autoCapitalize="none" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="Email Google de quem convidar" aria-label="Email" />
            <button className="btn" type="submit">Convidar</button>
          </div>
        </form>
        <p className="ajuda">A pessoa só precisa de entrar na app com essa conta Google. Não é enviado nenhum email: mande-lhe o link da app.</p>
      </div>

      <div className="cartao">
        <h3 style={{ marginTop: 0 }}>Esta lista</h3>
        <div className="adicionar" style={{ border: 0, padding: 0 }}>
          <div className="linha">
            <input type="text" value={nome} onChange={(e) => setNome(e.target.value)} aria-label="Nome da lista" />
            <button className="btn secundario" onClick={renomear} disabled={!nome.trim() || nome.trim() === lista.nome}>Renomear</button>
          </div>
        </div>
        <button className="btn perigo" style={{ marginTop: 10 }} onClick={sairOuApagar}>{souDono ? "Apagar lista" : "Sair da lista"}</button>
      </div>

      <div className="cartao">
        <h3 style={{ marginTop: 0 }}>Nova lista</h3>
        <form onSubmit={criarLista} className="adicionar" style={{ border: 0, padding: 0 }}>
          <div className="linha">
            <input type="text" value={novaLista} onChange={(e) => setNovaLista(e.target.value)} placeholder="Ex.: Churrasco de sábado" aria-label="Nome da nova lista" />
            <button className="btn" type="submit" disabled={!novaLista.trim()}>Criar</button>
          </div>
        </form>
      </div>

      <div className="cartao">
        <p className="ajuda" style={{ marginTop: 0 }}>Sessão iniciada como {props.euEmail}.</p>
        <button className="btn secundario" onClick={() => supabase.auth.signOut()}>Sair da conta</button>
      </div>
    </>
  );
}
