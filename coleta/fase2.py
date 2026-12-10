"""
Fase 2 - monta um catalogo pequeno (leite meio-gordo, achocolatado, Ice Tea)
no Continente e no Pingo Doce e mostra o resultado de cada item em duas
seccoes: embalagens individuais e packs, do mais barato ao mais caro.

Respeita o robots.txt, faz pausa entre pedidos e para um mercado se for
bloqueado, tal como a fase 1.
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.robotparser
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import requests

sys.path.insert(0, str(Path(__file__).parent))
from equivalencia import ITENS, ORDEM_TAMANHOS, classificar, norm, tamanho_ovo  # noqa: E402
from teste_viabilidade import (  # noqa: E402
    EXTRATORES, MERCADOS, USER_AGENT, Cliente, ler_sitemap, parece_bloqueio,
)

MAX_PAGINAS_POR_ITEM = int(os.environ.get("MAX_PAGINAS_POR_ITEM", "60"))
MAX_SITEMAPS = int(os.environ.get("MAX_SITEMAPS", "60"))
SAIDA = Path(os.environ.get("SAIDA", "saida"))
NOME_MERCADO = {"continente": "Continente", "pingodoce": "Pingo Doce"}


def urls_candidatas(urls: list[str]) -> dict[str, list[str]]:
    por_item: dict[str, list[str]] = {k: [] for k in ITENS}
    for url in urls:
        palavras = set(re.split(r"[^a-z0-9]+", norm(urlparse(url).path)))
        for chave, regra in ITENS.items():
            if any(all(p in palavras for p in grupo) for grupo in regra.palavras_url):
                # nao gastar pedidos com o que o nome ja exclui (sem lactose, soja...)
                if not any(t.strip() in palavras for t in regra.exclui if " " not in t.strip()):
                    por_item[chave].append(url)
    return por_item


def recolher_mercado(cliente: Cliente, mercado: str, base: str) -> tuple[list[dict], str]:
    resp = cliente.get(f"{base}/robots.txt")
    if parece_bloqueio(resp) or resp.status_code != 200:
        return [], f"robots.txt respondeu {resp.status_code}; mercado ignorado"
    regras = urllib.robotparser.RobotFileParser()
    regras.parse(resp.text.splitlines())
    fila = [l.split(":", 1)[1].strip() for l in resp.text.splitlines() if l.lower().startswith("sitemap:")]

    urls: list[str] = []
    lidos = 0
    while fila and lidos < MAX_SITEMAPS:
        sm = fila.pop(0)
        if not regras.can_fetch(USER_AGENT, sm):
            continue
        try:
            locs, estado = ler_sitemap(cliente, sm)
        except requests.RequestException:
            continue
        lidos += 1
        if estado != 200:
            continue
        subs = [l for l in locs if re.search(r"\.xml(\.gz)?$", l)]
        # so seguimos sub-sitemaps de produto (ou sem indicacao), para nao ler categorias/lojas
        fila += [s for s in subs if re.search(r"produ", s, re.I) or not re.search(r"categor|store|loja|content|folheto", s, re.I)]
        urls += [l for l in locs if l not in subs]
    candidatas = urls_candidatas(urls)
    print(f"[{mercado}] {lidos} sitemaps, {len(urls)} URLs; candidatas: " +
          ", ".join(f"{k}={len(v)}" for k, v in candidatas.items()))

    produtos: list[dict] = []
    for chave, lista in candidatas.items():
        for url in lista[:MAX_PAGINAS_POR_ITEM]:
            if not regras.can_fetch(USER_AGENT, url):
                continue
            try:
                r = cliente.get(url)
            except requests.RequestException as e:
                print(f"  rede: {url} {e}")
                continue
            if parece_bloqueio(r):
                return produtos, f"bloqueio ({r.status_code}) depois de {len(produtos)} paginas; parei sem contornar"
            if r.status_code != 200:
                continue
            d = EXTRATORES[mercado](r.text)
            d.pop("_ld", None)
            d.update(mercado=mercado, url=url, item_procurado=chave,
                     recolhido_em=datetime.now(timezone.utc).isoformat(timespec="seconds"))
            produtos.append(d)
        if len(lista) > MAX_PAGINAS_POR_ITEM:
            print(f"  aviso: {chave} tinha {len(lista)} candidatas, li so {MAX_PAGINAS_POR_ITEM}")
    return produtos, ""


def eur(v: float | None) -> str:
    return "" if v is None else f"{v:.2f} €".replace(".", ",")


def montar_resultado(chave: str, produtos: list[dict]) -> tuple[str, list[dict]]:
    regra = ITENS[chave]
    linhas_ok, fora = [], []
    vistos = set()
    for p in produtos:
        if p["url"] in vistos:
            continue
        c = classificar(regra, p["nome"], p["categoria"], p["embalagem"])
        if c.motivo == "nao corresponde ao item":
            continue
        vistos.add(p["url"])
        if not c.entra:
            fora.append((p, c))
            continue
        if not p.get("disponivel", True) or p["preco"] is None:
            fora.append((p, type(c)(False, c.certeza, "sem preco / indisponivel online", c.embalagem)))
            continue
        por_medida = p["preco"] / c.embalagem.total if c.embalagem and c.embalagem.total else None
        linhas_ok.append({**p, "_c": c, "por_medida": por_medida})

    # ordena pelo preco por litro/quilo: e o que mostra o que sai mesmo mais barato
    def chave_ordem(l: dict) -> tuple:
        return (l["por_medida"] is None, l["por_medida"] or 0, l["preco"])

    individuais = sorted([l for l in linhas_ok if not l["_c"].embalagem or l["_c"].embalagem.unidades == 1],
                         key=chave_ordem)
    packs = sorted([l for l in linhas_ok if l["_c"].embalagem and l["_c"].embalagem.unidades > 1],
                   key=chave_ordem)

    def tabela(linhas: list[dict]) -> list[str]:
        if not linhas:
            return ["_Nenhum produto._", ""]
        m = "ovo" if regra.medida == "un" else regra.medida
        melhor = min((l["por_medida"] for l in linhas if l["por_medida"]), default=None)
        out = [f"_Ordenado pelo **preço por {m}**, que mostra o que sai mesmo mais barato "
               f"quando os tamanhos são diferentes._", "",
               f"| | Preço por {m} | Marca | Produto | Mercado | Embalagem | Preço da embalagem | Origem |",
               "|---|---|---|---|---|---|---|---|"]
        for l in linhas:
            c = l["_c"]
            if l["por_medida"] and melhor:
                dif = (l["por_medida"] / melhor - 1) * 100
                selo = f"🏆 mais barato por {m}" if dif < 0.5 else f"+{dif:.0f}% por {m}"
            else:
                selo = "sem preço por " + m
            origem = "promoção" + (f" ({l['promo_texto']})" if l["promo_texto"] else "") if l["promocao"] else "site"
            if c.certeza == "baixa":
                origem += f" · ⚠️ confirmar: {c.motivo}"
            out.append(f"| {selo} | **{eur(l['por_medida'])}/{m}** | {l['marca']} | [{l['nome'][:45]}]({l['url']}) | "
                       f"{NOME_MERCADO[l['mercado']]} | {c.embalagem.descricao() if c.embalagem else '?'} | "
                       f"{eur(l['preco'])} | {origem} |")
        return out + [""]

    def excluidos() -> list[str]:
        if not fora:
            return []
        out = ["<details><summary>Excluídos (" + str(len(fora)) + ") e porquê</summary>", "",
               "| Produto | Mercado | Motivo |", "|---|---|---|"]
        out += [f"| {p['nome'][:50]} | {NOME_MERCADO[p['mercado']]} | {c.motivo} |" for p, c in fora]
        return out + ["", "</details>", ""]

    def serializar(linhas: list[dict]) -> list[dict]:
        return [{k: v for k, v in l.items() if k != "_c"} | {
            "embalagem_lida": c.embalagem.descricao() if (c := l["_c"]).embalagem else None,
            "unidades": c.embalagem.unidades if c.embalagem else None,
            "certeza": c.certeza,
            "seccao": l.get("tamanho") or ("pack" if c.embalagem and c.embalagem.unidades > 1 else "individual"),
        } for l in linhas]

    todos = [l for l in individuais + packs if l["por_medida"]]
    resumo = []
    if todos:
        b = min(todos, key=lambda l: l["por_medida"])
        onde = "pack" if b["_c"].embalagem and b["_c"].embalagem.unidades > 1 else "embalagem individual"
        rotulo = "ovo" if regra.medida == "un" else regra.medida
        contexto = "em qualquer tamanho" if regra.agrupar_por_tamanho else "contando individuais e packs"
        resumo = [f"> **Mais barato por {rotulo}, {contexto}:** {b['marca']} "
                  f"{b['_c'].embalagem.descricao()} no {NOME_MERCADO[b['mercado']]}, "
                  f"{eur(b['por_medida'])}/{rotulo}" + ("" if regra.agrupar_por_tamanho else f" ({onde})") + ".", ""]
    md = [f"## {regra.nome}", ""] + ([f"_{regra.nota}_", ""] if regra.nota else []) + resumo
    if regra.agrupar_por_tamanho:
        grupos: dict[str, list[dict]] = {}
        for l in sorted(individuais + packs, key=chave_ordem):
            l["tamanho"] = tamanho_ovo(l["nome"])
            grupos.setdefault(l["tamanho"], []).append(l)
        for t in sorted(grupos, key=lambda t: ORDEM_TAMANHOS.index(t) if t in ORDEM_TAMANHOS else 99):
            md += [f"### Tamanho {t}" if t != "tamanho não indicado" else "### Tamanho não indicado", ""] + tabela(grupos[t])
        md += excluidos()
        return "\n".join(md), serializar(individuais + packs)
    md += ["### Embalagens individuais", ""] + tabela(individuais) + \
         ["### Packs", ""] + tabela(packs)
    md += excluidos()
    return "\n".join(md), serializar(individuais + packs)


def main() -> int:
    SAIDA.mkdir(parents=True, exist_ok=True)
    cliente = Cliente()
    catalogo, notas = [], []
    for mercado, base in MERCADOS.items():
        try:
            prods, nota = recolher_mercado(cliente, mercado, base)
        except Exception as e:  # um mercado nao derruba o outro
            prods, nota = [], f"erro inesperado: {e!r}"
        catalogo += prods
        if nota:
            notas.append(f"- **{NOME_MERCADO[mercado]}**: {nota}")
    (SAIDA / "catalogo.json").write_text(json.dumps(catalogo, ensure_ascii=False, indent=1), encoding="utf-8")

    agora = datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M UTC")
    relatorio = [f"# Fase 2 - equivalência de produtos ({agora})", "",
                 f"{len(catalogo)} páginas de produto lidas. Preços com cartão de fidelização quando o site os mostra.", ""]
    relatorio += notas + ([""] if notas else [])
    resultados = {}
    for chave in ITENS:
        md, serial = montar_resultado(chave, catalogo)
        relatorio.append(md)
        resultados[chave] = serial
    (SAIDA / "resultados_itens.json").write_text(json.dumps(resultados, ensure_ascii=False, indent=1), encoding="utf-8")
    texto = "\n".join(relatorio)
    (SAIDA / "relatorio_fase2.md").write_text(texto, encoding="utf-8")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(texto)
    print(texto)
    return 0


if __name__ == "__main__":
    sys.exit(main())
