"""
Recolha de precos que grava no Supabase.

Modos:
  python coleta/recolha.py diario   -> de madrugada: procura itens novos (pendentes),
                                       volta a procurar os que tem mais de 7 dias, e
                                       atualiza o preco das melhores opcoes dos restantes.
                                       Para quando acaba o tempo (ORCAMENTO_MIN) e continua
                                       na noite seguinte.
  python coleta/recolha.py pedido N -> botao "Atualizar agora": so os itens da lista do pedido N.

Precisa da variavel SUPABASE_DB_URL (segredo no GitHub, nunca no codigo).
Respeita o robots.txt, faz pausa entre pedidos e para um mercado se for bloqueado.
"""

from __future__ import annotations

import os
import re
import sys
import time
import urllib.robotparser
from datetime import datetime, timezone
from pathlib import Path

import psycopg
import requests
from psycopg.rows import dict_row

sys.path.insert(0, str(Path(__file__).parent))
from busca import classificar_termo, pontuar_slug, slug_serve  # noqa: E402
from teste_viabilidade import EXTRATORES, MERCADOS, USER_AGENT, Cliente, ler_sitemap, parece_bloqueio  # noqa: E402

ORCAMENTO_MIN = float(os.environ.get("ORCAMENTO_MIN", "320"))   # GitHub corta aos 360
PAGINAS_DESCOBERTA = int(os.environ.get("PAGINAS_DESCOBERTA", "25"))  # por item e mercado
MELHORES_POR_MERCADO = int(os.environ.get("MELHORES_POR_MERCADO", "5"))  # atualizados todos os dias
DIAS_REDESCOBERTA = int(os.environ.get("DIAS_REDESCOBERTA", "7"))
INICIO = time.time()

# no GitHub Actions o Python guarda as mensagens e so as mostra no fim; assim aparecem na hora
sys.stdout.reconfigure(line_buffering=True)


def tempo_acabou() -> bool:
    return (time.time() - INICIO) / 60 > ORCAMENTO_MIN


def agora() -> datetime:
    return datetime.now(timezone.utc)


class Mercado:
    """Um mercado: regras do robots.txt, lista de enderecos de produto (dos sitemaps) e estado de bloqueio."""

    def __init__(self, nome: str, base: str, cliente: Cliente):
        self.nome, self.base, self.cliente = nome, base, cliente
        self.regras: urllib.robotparser.RobotFileParser | None = None
        self.urls: list[str] | None = None
        self.bloqueado = ""

    def preparar(self) -> bool:
        if self.regras is not None or self.bloqueado:
            return not self.bloqueado
        r = self.cliente.get(f"{self.base}/robots.txt")
        if parece_bloqueio(r) or r.status_code != 200:
            self.bloqueado = f"robots.txt respondeu {r.status_code}"
            return False
        self.regras = urllib.robotparser.RobotFileParser()
        self.regras.parse(r.text.splitlines())
        self._sitemaps = [l.split(":", 1)[1].strip() for l in r.text.splitlines() if l.lower().startswith("sitemap:")]
        return True

    def enderecos(self) -> list[str]:
        if self.urls is not None:
            return self.urls
        self.urls = []
        if not self.preparar():
            return self.urls
        fila, lidos = list(self._sitemaps), 0
        while fila and lidos < 80:
            sm = fila.pop(0)
            if not self.regras.can_fetch(USER_AGENT, sm):
                continue
            try:
                locs, estado = ler_sitemap(self.cliente, sm)
            except requests.RequestException:
                continue
            lidos += 1
            if estado != 200:
                continue
            subs = [l for l in locs if re.search(r"\.xml(\.gz)?$", l)]
            fila += [s for s in subs if re.search(r"produ", s, re.I) or not re.search(r"categor|store|loja|content|folheto", s, re.I)]
            self.urls += [l for l in locs if l not in subs]
        print(f"[{self.nome}] {lidos} sitemaps, {len(self.urls)} enderecos de produto")
        return self.urls

    def ler_produto(self, url: str) -> dict | None:
        if self.bloqueado or not self.preparar() or not self.regras.can_fetch(USER_AGENT, url):
            return None
        try:
            r = self.cliente.get(url)
        except requests.RequestException as e:
            print(f"  rede: {url} {e}")
            return None
        if parece_bloqueio(r):
            self.bloqueado = f"bloqueio ({r.status_code}) em {agora():%d/%m %H:%M}"
            print(f"[{self.nome}] {self.bloqueado}: paro este mercado, sem contornar")
            return None
        if r.status_code == 404:
            return {"removido": True}
        if r.status_code != 200:
            return None
        d = EXTRATORES[self.nome](r.text)
        d.pop("_ld", None)
        return d


# ------------------------------------------------------------------ banco

def gravar_produto(db, mercado: str, url: str, d: dict) -> int:
    from equivalencia import ler_embalagem
    emb = ler_embalagem(d.get("embalagem", ""), d.get("nome", "")) or \
        ler_embalagem(d.get("embalagem", ""), d.get("nome", ""), contar_unidades=True)
    disponivel = bool(d.get("disponivel", True)) and d.get("preco") is not None
    row = db.execute("""
        insert into produtos (mercado, url, nome, marca, categoria, embalagem, unidades, qtd_unidade, medida,
                              preco, preco_antes, promocao, promo_texto, disponivel, preco_em, visto_em)
        values (%(m)s, %(u)s, %(nome)s, %(marca)s, %(cat)s, %(emb)s, %(un)s, %(q)s, %(med)s,
                %(preco)s, %(antes)s, %(promo)s, %(ptxt)s, %(disp)s, now(), now())
        on conflict (url) do update set
          nome = excluded.nome, marca = excluded.marca, categoria = excluded.categoria,
          embalagem = excluded.embalagem, unidades = excluded.unidades, qtd_unidade = excluded.qtd_unidade,
          medida = excluded.medida, preco = coalesce(excluded.preco, produtos.preco),
          preco_antes = excluded.preco_antes, promocao = excluded.promocao, promo_texto = excluded.promo_texto,
          disponivel = excluded.disponivel, preco_em = now(), visto_em = now()
        returning id""", {
        "m": mercado, "u": url, "nome": d.get("nome", ""), "marca": d.get("marca", ""), "cat": d.get("categoria", ""),
        "emb": d.get("embalagem", ""), "un": emb.unidades if emb else None, "q": emb.qtd_unidade if emb else None,
        "med": emb.medida if emb else None, "preco": d.get("preco"), "antes": d.get("preco_antes"),
        "promo": bool(d.get("promocao")), "ptxt": d.get("promo_texto", "") or "", "disp": disponivel,
    }).fetchone()
    return row["id"]


def reclassificar(db, termo: dict) -> int:
    """Volta a classificar todos os produtos ja ligados ao termo; devolve quantos entram."""
    # os precos anotados a mao na loja nunca sao reclassificados nem relidos
    prods = db.execute("""select p.* from produtos p join termo_produto tp on tp.produto_id = p.id
                          where tp.termo_id = %s and not p.manual""", (termo["id"],)).fetchall()
    res = classificar_termo(termo["chave"], termo["nome"], prods)
    for pid, r in res.items():
        db.execute("""update termo_produto set entra = %s, certeza = %s, motivo = %s, seccao = %s
                      where termo_id = %s and produto_id = %s""",
                   (r.entra, r.certeza, r.motivo[:200], r.seccao, termo["id"], pid))
    return sum(1 for r in res.values() if r.entra)


def descobrir(db, mercados: dict[str, Mercado], termo: dict) -> None:
    """Procura nos sitemaps as paginas que parecem deste item, le-as e classifica."""
    print(f"descobrir: {termo['nome']}")
    for m in mercados.values():
        if m.bloqueado:
            continue
        candidatas = [u for u in m.enderecos() if slug_serve(termo["chave"], termo["nome"], u)]
        ja = {r["url"]: r["id"] for r in db.execute("select id, url from produtos where mercado = %s", (m.nome,)).fetchall()}
        # produtos que ja conhecemos (de outros itens) entram logo, sem ler a pagina de novo;
        # as leituras ficam para os que ainda nao conhecemos, primeiro os de nome mais certo
        for url in candidatas:
            if url in ja:
                db.execute("""insert into termo_produto (termo_id, produto_id, entra) values (%s, %s, false)
                              on conflict do nothing""", (termo["id"], ja[url]))
        candidatas = sorted((u for u in candidatas if u not in ja), key=lambda u: pontuar_slug(termo["chave"], termo["nome"], u))
        for url in candidatas[:PAGINAS_DESCOBERTA]:
            if tempo_acabou():
                return
            d = m.ler_produto(url)
            if not d or d.get("removido"):
                continue
            pid = gravar_produto(db, m.nome, url, d)
            db.execute("""insert into termo_produto (termo_id, produto_id, entra) values (%s, %s, false)
                          on conflict do nothing""", (termo["id"], pid))
        db.commit()
    n = reclassificar(db, termo)
    db.execute("update termos set estado = %s, descoberto_em = now(), nota = %s where id = %s",
               ("pronto" if n else "sem_resultados", "" if n else "nenhum produto equivalente encontrado", termo["id"]))
    db.commit()
    print(f"  -> {n} produtos equivalentes")


def refrescar(db, mercados: dict[str, Mercado], termo: dict) -> None:
    """Atualiza so o preco das melhores opcoes de cada mercado (e dos produtos fixados em alguma lista)."""
    prods = db.execute("""
        with ord as (
          select p.*, row_number() over (partition by p.mercado
                   order by p.preco / nullif(p.unidades * p.qtd_unidade, 0) nulls last) as pos
          from produtos p join termo_produto tp on tp.produto_id = p.id
          where tp.termo_id = %(t)s and tp.entra and not p.manual)
        select * from ord where pos <= %(k)s
        union
        select p.*, 0 from produtos p join escolhas e on e.produto_id = p.id
        where e.termo_id = %(t)s and e.tipo = 'fixar' and not p.manual""",
        {"t": termo["id"], "k": MELHORES_POR_MERCADO}).fetchall()
    for p in prods:
        if tempo_acabou():
            return
        m = mercados.get(p["mercado"])
        if not m or m.bloqueado:
            continue
        d = m.ler_produto(p["url"])
        if d is None:
            continue
        if d.get("removido"):
            db.execute("update produtos set disponivel = false, preco_em = now() where id = %s", (p["id"],))
        else:
            gravar_produto(db, m.nome, p["url"], d)
    db.commit()


def processar(db, mercados, termo: dict) -> None:
    dias = (agora() - termo["descoberto_em"]).days if termo["descoberto_em"] else None
    # itens sem resultados voltam a ser procurados ao fim de 2 dias (as regras podem ter melhorado)
    velho = dias is None or dias >= DIAS_REDESCOBERTA or (termo["estado"] == "sem_resultados" and dias >= 2)
    try:
        if termo["estado"] == "pendente" or velho:
            descobrir(db, mercados, termo)
        else:
            refrescar(db, mercados, termo)
    except Exception as e:  # um item nunca derruba os outros
        db.rollback()
        db.execute("update termos set estado = 'erro', nota = %s where id = %s", (repr(e)[:300], termo["id"]))
        db.commit()
        print(f"  erro em {termo['nome']}: {e!r}")


def avisar_bloqueios(mercados) -> None:
    for m in mercados.values():
        if m.bloqueado:
            print(f"::warning::{m.nome}: {m.bloqueado}. Este mercado ficou sem precos novos nesta execucao.")


def main() -> int:
    modo = sys.argv[1] if len(sys.argv) > 1 else "diario"
    cliente = Cliente()
    mercados = {n: Mercado(n, b, cliente) for n, b in MERCADOS.items()}
    with psycopg.connect(os.environ["SUPABASE_DB_URL"], row_factory=dict_row, prepare_threshold=None) as db:
        if modo == "pedido":
            pid = int(sys.argv[2])
            termos = db.execute("""
                select distinct t.* from termos t join itens_lista i on i.termo_id = t.id
                join pedidos_atualizacao p on p.lista_id = i.lista_id
                where p.id = %s and not i.comprado""", (pid,)).fetchall()
            # itens novos (ainda sem precos) primeiro: sao os que a pessoa esta a espera de ver
            termos.sort(key=lambda t: t["estado"] != "pendente")
            db.execute("update pedidos_atualizacao set estado = 'a_correr', total = %s, feitos = 0 where id = %s",
                       (len(termos), pid))
            db.commit()
            for i, t in enumerate(termos, 1):
                if tempo_acabou():
                    break
                if t["estado"] in ("pronto", "sem_resultados"):
                    reclassificar(db, t)   # regras novas valem logo, sem esperar pela madrugada
                    db.commit()
                processar(db, mercados, t)
                db.execute("update pedidos_atualizacao set feitos = %s where id = %s", (i, pid))
                db.commit()
            # itens postos na lista enquanto esta atualizacao corria
            vistos = {t["id"] for t in termos}
            for t in db.execute("""
                    select distinct t.* from termos t join itens_lista i on i.termo_id = t.id
                    join pedidos_atualizacao p on p.lista_id = i.lista_id
                    where p.id = %s and not i.comprado and t.estado = 'pendente'""", (pid,)).fetchall():
                if t["id"] in vistos or tempo_acabou():
                    continue
                processar(db, mercados, t)
                db.commit()
            nota = "; ".join(f"{m.nome}: {m.bloqueado}" for m in mercados.values() if m.bloqueado)
            db.execute("""update pedidos_atualizacao set estado = %s, nota = %s, terminado_em = now()
                          where id = %s""", ("erro" if nota and not termos else "feito", nota, pid))
            db.commit()
        else:
            # primeiro volta a classificar tudo o que ja temos (rapido: so banco), para as regras novas valerem logo
            for t0 in db.execute("select * from termos where estado in ('pronto', 'sem_resultados')").fetchall():
                n = reclassificar(db, t0)
                db.execute("update termos set estado = %s where id = %s", ("pronto" if n else "sem_resultados", t0["id"]))
            db.commit()
            print("reclassificacao feita")
            ordem = """order by (estado = 'pendente') desc, descoberto_em nulls first, id"""
            termos = db.execute(f"select * from termos where estado <> 'erro' or pedido_em > now() - interval '2 days' {ordem}").fetchall()
            print(f"{len(termos)} itens para tratar")
            feitos = 0
            for t in termos:
                if tempo_acabou():
                    print(f"tempo esgotado: {feitos}/{len(termos)} tratados; o resto fica para a proxima noite")
                    break
                processar(db, mercados, t)
                feitos += 1
    avisar_bloqueios(mercados)
    return 0


if __name__ == "__main__":
    sys.exit(main())
