"""
Como procurar cada item generico nos mercados.

- Itens com regra propria (leite, achocolatado, ovos, Ice Tea...) usam equivalencia.py.
- Os outros usam uma regra generica: as palavras do item tem de estar no nome do
  produto; a medida mais comum (L, kg ou unidades) define a comparacao; a categoria
  mais comum confirma. O que for duvidoso fica com certeza "baixa".
- AJUSTES corrige itens cujo nome na lista nao bate com o nome nos sites.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from equivalencia import ITENS, Classificacao, Embalagem, classificar, ler_embalagem, norm, unidades_no_nome, tamanho_ovo

PARAGEM = {"de", "do", "da", "dos", "das", "em", "com", "para", "pra", "e", "a", "o", "tipo", "ou", "no", "na", "light"}
MARCA_PROPRIA = {"continente": ("continente", "e leclerc"), "pingodoce": ("pingo doce",),
                 "auchan": ("auchan", "pouce", "polegar", "mmm"),
                 "mercadona": ("hacendado", "deliplus", "bosque verde", "compy"),
                 "lidl": ("lidl", "milbona", "solevita", "freeway", "w5", "cien", "deluxe", "pilos", "chef select",
                          "crownfield", "golden sun", "alesto", "combino", "vitasia", "baresa", "italiamo", "dulcita",
                          "favorina", "bellarom", "cachet", "fin carre", "realvalle", "lord nelson", "oaklands")}

# chave do termo -> chave da regra propria em equivalencia.ITENS
REGRA_PROPRIA = {
    "leite meio-gordo": "leite meio-gordo", "leite meio gordo": "leite meio-gordo", "leite": "leite meio-gordo",
    "achocolatado": "achocolatado", "achocolatado (caixinhas)": "achocolatado",
    "achocolatado em po": "achocolatado em po",
    "ice tea": "ice tea", "ice tea (caixinhas)": "ice tea", "icetea": "ice tea",
    "ovos": "ovos", "ovo": "ovos",
}


# ---------------------------------------------------------------- tamanho e quantidade no nome
_UNIDADES = {"kg": ("kg", 1), "quilo": ("kg", 1), "quilos": ("kg", 1), "kilo": ("kg", 1), "kilos": ("kg", 1),
             "g": ("kg", 0.001), "gr": ("kg", 0.001), "grs": ("kg", 0.001), "grama": ("kg", 0.001), "gramas": ("kg", 0.001),
             "l": ("L", 1), "lt": ("L", 1), "lts": ("L", 1), "litro": ("L", 1), "litros": ("L", 1),
             "ml": ("L", 0.001), "cl": ("L", 0.01)}
_RE_TAM = re.compile(r"(?<![a-z0-9])(\d+(?:[.,]\d+)?|um|uma|meio|meia)\s*(" + "|".join(sorted(_UNIDADES, key=len, reverse=True)) + r")(?![a-z0-9])")
_PALAVRA_NUM = {"um": 1.0, "uma": 1.0, "meio": 0.5, "meia": 0.5}


def separar_tamanho(texto: str) -> tuple[str, tuple[float, str] | None]:
    """'Ketchup 560 g' -> ('ketchup', (0.56, 'kg')). Tambem tira um numero solto (quantidade), ex. 'ovos 24'."""
    t = norm(texto)
    tam = None
    m = _RE_TAM.search(t)
    if m:
        n = _PALAVRA_NUM.get(m.group(1)) or float(m.group(1).replace(",", "."))
        medida, fator = _UNIDADES[m.group(2)]
        tam = (round(n * fator, 4), medida)
        t = t[:m.start()] + " " + t[m.end():]
    t = re.sub(r"(?<![a-z0-9.,])\d+(?![a-z0-9.,])", " ", t)   # numero solto = quantidade, nao conta na busca
    return re.sub(r"\s+", " ", t).strip(), tam


@dataclass
class Ajuste:
    alternativas: list[list[str]]                  # basta um grupo; todas as palavras do grupo no nome
    exclui: list[str] = field(default_factory=list)
    marca_propria: bool = False
    light: bool = False                            # exigir "light"/"magro"/"zero" no nome


AJUSTES: dict[str, Ajuste] = {
    "cola zero (marca propria do mercado)": Ajuste([["cola", "zero"]], marca_propria=True),
    "racao cao raca pequena (marca propria do mercado)": Ajuste(
        [["racao", "cao", "pequen"], ["racao", "cao", "mini"], ["alimento", "cao", "pequen"], ["racao", "cao", "small"]],
        exclui=["gato", "humida", "lata", "snack", "biscoito"], marca_propria=True),
    "queijo fundido em porcoes light (tipo vaca que ri)": Ajuste(
        [["queijo", "fundido"], ["queijo", "porco"], ["vaca", "ri"]], light=True),
    "queijo para barrar light": Ajuste([["queijo", "barrar"], ["queijo", "creme"], ["requeijao"]], light=True),
    "queijo mozzarella fatiado": Ajuste([["mozzarella", "fatia"], ["mozarela", "fatia"]]),
    "queijo fatiado light": Ajuste([["queijo", "fatia"]], light=True),
    "panados de frango": Ajuste([["panado", "frango"], ["panado"]], exclui=["peixe", "pescada"]),
    "douradinhos / peixe panado": Ajuste([["douradinho"], ["peixe", "panado"], ["pescada", "panada"]]),
    "linguica / chourico": Ajuste([["linguica"], ["chourico"]], exclui=["sopa", "pao", "pizza"]),
    "atum em lata": Ajuste([["atum"]], exclui=["pate", "salada", "pizza", "sandes", "sushi", "gato"]),
    "acucar branco": Ajuste([["acucar", "branco"], ["acucar", "granulado"], ["acucar", "refinado"], ["acucar", "fino"]],
                            exclui=["zero", "mascavado", "moreno", "amarelo", "coco", "cana",
                                    "po", "baunilha", "sem", "bolo", "algodao", "biologico", "bio"]),
    "sal fino": Ajuste([["sal", "fino"], ["sal", "mesa"]], exclui=["grosso", "maquina", "loica", "banho", "chips", "batata"]),
    "oleo alimentar": Ajuste([["oleo", "alimentar"], ["oleo", "girassol"], ["oleo", "vegetal"]], exclui=["bebe", "corpo", "motor", "spray", "massagem"]),
    "molho / polpa de tomate": Ajuste([["polpa", "tomate"], ["molho", "tomate"], ["tomate", "triturado"]], exclui=["ketchup"]),
    "baguete / pao": Ajuste([["baguete"], ["pao", "bijou"]], exclui=["congelad"]),
    "tostas / croutons": Ajuste([["tosta"], ["crouton"], ["bolacha", "arroz"]], exclui=["mista", "queijo", "fiambre"]),
    "tortilhas (wraps)": Ajuste([["tortilha"], ["wrap"]], exclui=["chips", "nacho"]),
    "bolachas / bolinhos (lanche)": Ajuste([["bolacha"], ["bolinho"]], exclui=["arroz", "cao", "agua", "sal", "salgada"]),
    "chas": Ajuste([["cha"], ["infusao"]], exclui=["chave", "chao", "chapa"]),
    "licor de anis": Ajuste([["anis"], ["anisado"]], exclui=["semente", "estrelado", "estrela", "cha", "infusao"]),
    "whey / batido proteico": Ajuste([["whey"], ["batido", "proteico"], ["proteina", "po"]]),
    "cafe moido": Ajuste([["cafe", "moido"]], exclui=["capsula", "grao", "soluvel"]),
    "cafe em capsulas": Ajuste([["cafe", "capsula"], ["capsula", "compativel"]], exclui=["descafeinado", "cha", "chocolate"]),
    "papel higienico": Ajuste([["papel", "higienico"]], exclui=["humido"]),
    "rolo de cozinha": Ajuste([["rolo", "cozinha"], ["papel", "cozinha"]]),
    "detergente da roupa": Ajuste([["detergente", "roupa"], ["detergente", "liquido", "maquina"]], exclui=["loica", "amaciador"]),
    "pastilhas da maquina da loica": Ajuste([["pastilha", "loica"], ["capsula", "loica"], ["detergente", "maquina", "loica"]]),
    "detergente da loica": Ajuste([["detergente", "loica"]], exclui=["maquina", "pastilha", "capsula"]),
    "iogurte": Ajuste([["iogurte"]], exclui=["gelado", "bolacha", "cereal", "barra"]),
    "carne picada": Ajuste([["carne", "picada"]]),
    "peito de frango": Ajuste([["peito", "frango"], ["bife", "frango"]], exclui=["fiambre", "panado"]),
    "banana": Ajuste([["banana"]], exclui=["chips", "seca", "pao", "iogurte", "bebida", "batido"]),
    "batata": Ajuste([["batata"]], exclui=["doce", "frita", "chips", "pala", "pure", "congelad", "palha"]),
    "salada (alface / saco)": Ajuste([["alface"], ["salada", "mista"], ["salada", "saco"]], exclui=["molho", "fruta", "atum", "frango"]),
    "flocos de aveia": Ajuste([["flocos", "aveia"], ["aveia"]], exclui=["bebida", "bolacha", "barra", "farelo", "farinha"]),
    "sementes de chia": Ajuste([["chia"]], exclui=["pao", "bolacha", "iogurte"]),
    "sementes de linhaca": Ajuste([["linhaca"]], exclui=["pao", "bolacha"]),
    "mel": Ajuste([["mel"]], exclui=["melao", "melancia", "melo", "bolacha", "iogurte", "cereais", "caramelo", "mostarda"]),
    "vinho tinto": Ajuste([["vinho", "tinto"]], exclui=["vinagre"]),
    "ketchup": Ajuste([["ketchup"]]),
    "maionese": Ajuste([["maionese"]]),
    "natas": Ajuste([["natas"]], exclui=["gelado", "bolo"]),
    "pao de forma": Ajuste([["pao", "forma"]], exclui=["integral", "sem", "codea"]),
    "pao de forma integral": Ajuste([["pao", "forma", "integral"]]),
    "pao de cachorro/hamburguer": Ajuste([["pao", "hamburguer"], ["pao", "cachorro"], ["pao", "hot", "dog"]]),
    "hamburgueres": Ajuste([["hamburguer"]], exclui=["pao", "molho", "vegetal"]),
    "batata frita congelada": Ajuste([["batata", "frita", "congelad"], ["batata", "pala"]], exclui=["chips"]),
}


def palavras(texto: str) -> list[str]:
    """Palavras significativas, no singular aproximado."""
    out = []
    for p in norm(texto).replace(",", " ").replace(".", " ").split():
        if p in PARAGEM or len(p) < 2 or p.isdigit():
            continue
        if len(p) > 3 and p.endswith("s"):
            p = p[:-1]
        out.append(p)
    return out


def _sem_parenteses(nome: str) -> str:
    return re.sub(r"\(.*?\)", " ", nome)


def _principal(lista_ws: list[str], palavra: str) -> bool:
    if not lista_ws:
        return False
    primeira = lista_ws[0]
    return any(primeira == alvo.split()[0] for alvo in SINONIMOS.get(palavra, [palavra]))


def ajuste_para(chave: str, nome: str) -> Ajuste:
    if chave in AJUSTES:
        return AJUSTES[chave]
    base = _sem_parenteses(nome)
    alternativas = []
    for parte in base.split("/"):
        for variante in variantes_idioma(parte):
            ws = palavras(variante)
            if ws and ws not in alternativas:
                alternativas.append(ws)
    return Ajuste(alternativas or [palavras(nome)], light="light" in norm(nome))


# Portugues do Brasil -> como os mercados de Portugal escrevem.
# O nome original continua a valer; isto so ACRESCENTA a forma portuguesa.
# Para acrescentar uma palavra nova: "como se escreve na lista": ["como aparece no site", ...]
VARIANTES_IDIOMA = {
    "creme de leite": ["natas"],
    "carne moida": ["carne picada"],
    "presunto": ["fiambre"],
    "suco": ["sumo"],
    "sorvete": ["gelado"],
    "picole": ["gelado"],
    "abacaxi": ["ananas"],
    "geleia": ["doce", "compota"],
    "requeijao": ["queijo creme", "queijo barrar"],
    "biscoito": ["bolacha"],
    "torrada": ["tosta"],
    "mascavo": ["mascavado"],
    "mussarela": ["mozzarella"],
    "catchup": ["ketchup"],
    "leite desnatado": ["leite magro"],
    "leite semidesnatado": ["leite meio gordo"],
    "desnatado": ["magro"],
    "extrato de tomate": ["concentrado de tomate"],
    "file": ["filete", "bife"],
    "costela": ["entrecosto"],
    "bisteca": ["costeleta"],
    "pao frances": ["papo seco", "carcaca"],
    "salgadinho": ["aperitivo", "snack"],
    "chiclete": ["pastilha elastica"],
    "abobrinha": ["curgete"],
    "pimentao": ["pimento"],
    "cebolinha": ["cebolinho"],
    "alho poro": ["alho frances"],
    "repolho": ["couve"],
    "vagem": ["feijao verde"],
    "grao de bico": ["grao"],
    "aipim": ["mandioca"],
    "macaxeira": ["mandioca"],
    "mexerica": ["tangerina"],
    "creme dental": ["pasta de dentes", "dentifrico"],
    "fio dental": ["fio dentario"],
    "absorvente": ["penso higienico"],
    "desodorante": ["desodorizante"],
    "xampu": ["champo"],
    "amaciante": ["amaciador"],
    "agua sanitaria": ["lixivia"],
    "sabao em po": ["detergente roupa po"],
    "sabao liquido": ["detergente roupa liquido"],
    "detergente de louca": ["detergente loica"],
    "louca": ["loica"],
    # os sites quase nunca escrevem "lavar": "Sal Maquina Loica", "Detergente Maquina Roupa"
    "maquina de lavar loica": ["maquina loica", "maquina"],
    "maquina lavar loica": ["maquina loica", "maquina"],
    "maquina de lavar louca": ["maquina loica", "maquina"],
    "maquina lavar louca": ["maquina loica", "maquina"],
    "maquina de lavar roupa": ["maquina roupa", "roupa"],
    "maquina lavar roupa": ["maquina roupa", "roupa"],
    "lava loica": ["loica"],
    "lava louca": ["loica"],
    "papel toalha": ["rolo cozinha"],
    "esponja de aco": ["palha de aco"],
    "geladeira": ["frigorifico"],
    "espaguete": ["esparguete"],
    "spaghetti": ["esparguete"],
    "talharim": ["tagliatelle"],
    "parafuso": ["fusilli", "espirais"],
    "penne": ["penne", "pene"],
    "aletria": ["aletria"],
}


def variantes_idioma(texto: str) -> list[str]:
    """O texto original mais as versoes com as palavras do Brasil trocadas pelas de Portugal."""
    base = " " + norm(texto) + " "
    saida = [base]
    for br, pts in sorted(VARIANTES_IDIOMA.items(), key=lambda kv: -len(kv[0])):
        novas = []
        for t in saida:
            if f" {br} " in t:
                novas += [t.replace(f" {br} ", f" {pt} ") for pt in pts]
        saida += [n for n in novas if n not in saida]
    return [t.strip() for t in saida]


# como as pessoas escrevem na lista -> como os sites escrevem no nome do produto
SINONIMOS = {
    "lata": ["lata", "cozido", "conserva", "enlatado"],
    "enlatado": ["lata", "cozido", "conserva", "enlatado"],
    "conserva": ["lata", "cozido", "conserva"],
    "caixinha": ["caixinha", "pack", "uht", "brik"],
    "garrafa": ["garrafa", "pet"],
    "congelado": ["congelad", "ultracongelad"],
    "integral": ["integral", "gordo"],
    "moida": ["moida", "picada"],
    "moido": ["moido", "picado"],
    "macarrao": ["massa", "esparguete", "macarrao"],
    "espaguete": ["esparguete", "espaguete"],
    "mussarela": ["mozzarella", "mozarela", "mussarela"],
    "requeijao": ["requeijao", "queijo creme", "barrar"],
    # "branco" no acucar: os sites escrevem muitas vezes so "granulado" ou "refinado"
    "branco": ["branco", "granulado", "refinado"],
    "mascavo": ["mascavado", "mascavo"],
}


def _contem(conjunto: set[str], palavra: str) -> bool:
    # prefixo, para aguentar "porco" -> "porcoes", "fatia" -> "fatiado", "pequen" -> "pequena"
    for alvo in SINONIMOS.get(palavra, [palavra]):
        partes = alvo.split()
        if all(any(w == p or w.startswith(p) for w in conjunto) for p in partes):
            return True
    return False


def slug_produto(url: str) -> str:
    """A parte do endereco com o nome do produto (no Auchan e no Lidl o fim do endereco e so um numero)."""
    partes = [p for p in url.split("?")[0].rstrip("/").split("/") if "-" in p]
    return partes[-1] if partes else url.rsplit("/", 1)[-1]


def _limpo(chave: str, nome: str):
    nome_l, tam = separar_tamanho(nome)
    chave_l, _ = separar_tamanho(chave)
    return chave_l, nome_l, tam


def slug_serve(chave: str, nome: str, url: str) -> bool:
    """O endereco da pagina parece ser deste item? (para escolher que paginas ler)"""
    chave, nome, _ = _limpo(chave, nome)
    if chave in REGRA_PROPRIA:
        regra = ITENS[REGRA_PROPRIA[chave]]
        ws = set(re.split(r"[^a-z0-9]+", norm(url)))
        if not any(all(p in ws for p in g) for g in regra.palavras_url):
            return False
        return not any(t.strip() in ws for t in regra.exclui if " " not in t.strip())
    aj = ajuste_para(chave, nome)
    ws = set(palavras(" ".join(re.split(r"[^a-z0-9]+", norm(slug_produto(url))))))
    if not any(all(_contem(ws, p) for p in g) for g in aj.alternativas):
        return False
    return not any(_contem(ws, t) for t in aj.exclui)


@dataclass
class Resultado:
    entra: bool
    certeza: str
    motivo: str
    seccao: str
    emb: Embalagem | None


def _e_marca_propria(mercado: str, marca: str, nome: str) -> bool:
    alvo = f" {norm(marca)} {norm(nome)} "
    return any(f" {m} " in alvo or alvo.strip().startswith(m) for m in MARCA_PROPRIA.get(mercado, ()))


def pontuar_slug(chave: str, nome: str, url: str) -> tuple:
    """Para ler primeiro as paginas com o nome mais certo (menor = melhor):
    comeca pela palavra principal do item? quantas palavras a mais tem?"""
    chave, nome, _ = _limpo(chave, nome)
    alvo = ajuste_para(chave, nome).alternativas if chave not in REGRA_PROPRIA else [palavras(nome)]
    ws = palavras(" ".join(re.split(r"[^a-z0-9]+", norm(slug_produto(url)))))
    ws = [w for w in ws if not w.isdigit() and not re.fullmatch(r"\d+[a-z]{0,3}", w)]
    termo_ws = {w for g in alvo for w in g}
    comeca = any(ws and _principal(ws, g[0]) for g in alvo if g)
    extra = sum(1 for w in ws if not _contem(termo_ws, w) and not any(_contem({w}, t) for t in termo_ws))
    return (0 if comeca else 1, extra, len(ws))


def _filtrar_tamanho(out: dict, tam) -> dict:
    if not tam:
        return out
    alvo, medida = tam
    for pid, r in out.items():
        if r.entra and r.emb:
            if r.emb.medida != medida or abs(r.emb.qtd_unidade - alvo) > max(0.002, alvo * 0.01):
                out[pid] = Resultado(False, "alta", "tamanho diferente do pedido", r.seccao, r.emb)
    return out


def classificar_termo(chave: str, nome_termo: str, produtos: list[dict]) -> dict[int, Resultado]:
    """Classifica todos os produtos candidatos de um termo de uma vez
    (a regra generica precisa de ver o conjunto para escolher a medida e a categoria)."""
    # o tamanho escrito no nome (itens antigos, ex. "Sal maquina 2 kg") nao filtra: a app mostra-o em destaque
    chave, nome_termo, _ = _limpo(chave, nome_termo)
    return _classificar(chave, nome_termo, produtos)


def _classificar(chave: str, nome_termo: str, produtos: list[dict]) -> dict[int, Resultado]:
    out: dict[int, Resultado] = {}

    if chave in REGRA_PROPRIA:
        regra = ITENS[REGRA_PROPRIA[chave]]
        for p in produtos:
            c: Classificacao = classificar(regra, p["nome"], p["categoria"], p["embalagem"])
            if c.motivo == "nao corresponde ao item":
                out[p["id"]] = Resultado(False, "alta", "não corresponde ao item", "", c.embalagem)
                continue
            if regra.agrupar_por_tamanho:
                seccao = tamanho_ovo(p["nome"])
            else:
                seccao = "pack" if c.embalagem and c.embalagem.unidades > 1 else "individual"
            out[p["id"]] = Resultado(c.entra, c.certeza, c.motivo, seccao, c.embalagem)
        return out

    aj = ajuste_para(chave, nome_termo)
    provisorios = []
    for p in produtos:
        lista_ws = palavras(p["nome"])
        # no inicio do nome podem vir a marca do produto ("Compal Feijao Frade" -> "Feijao Frade")
        # e palavras que a pessoa escreveu no item, como a marca ("L'Oreal Paris Elvive Oleo..." serve
        # para "Oleo Elvive"); qualquer outra palavra antes da principal faz o produto nao servir
        marca_ws = set(palavras(p.get("marca", "") or ""))
        outros = {w for g in aj.alternativas for w in g[1:]}
        saltadas = set()
        while len(lista_ws) > 1:
            w0 = lista_ws[0]
            if any(w0 == o or w0.startswith(o) for o in outros):
                saltadas.add(w0)
            elif w0 not in marca_ws:
                break
            lista_ws = lista_ws[1:]
        ws = set(lista_ws) | saltadas
        # o nome tem de COMECAR pela palavra principal do item, e ela tem de ser ela mesma
        # ("Acucar Branco X" sim; "Iogurte com Acucar", "Bolacha de Acucar" e "Iogurte Acucarado" nao)
        if not any(all(_contem(ws, w) for w in g) and _principal(lista_ws, g[0]) for g in aj.alternativas):
            out[p["id"]] = Resultado(False, "alta", "não corresponde ao item", "", None)
            continue
        excl = next((t for t in aj.exclui if _contem(ws, t)), None)
        if excl:
            out[p["id"]] = Resultado(False, "alta", f"excluído: '{excl}'", "", None)
            continue
        if aj.light and not ({"light", "magro", "magra", "zero", "0"} & set(norm(p["nome"]).split())):
            out[p["id"]] = Resultado(False, "alta", "não é light", "", None)
            continue
        if aj.marca_propria and not _e_marca_propria(p["mercado"], p.get("marca", ""), p["nome"]):
            out[p["id"]] = Resultado(False, "alta", "não é marca própria do mercado", "", None)
            continue
        emb = ler_embalagem(p["embalagem"], p["nome"]) or ler_embalagem(p["embalagem"], p["nome"], contar_unidades=True)
        if emb and emb.unidades == 1:
            n = unidades_no_nome(p["nome"])
            if n and "x" not in (p["embalagem"] or "").lower():
                emb = Embalagem(n, round(emb.qtd_unidade / n, 4), emb.medida) if emb.qtd_unidade / n >= 0.01 else emb
        provisorios.append((p, emb))

    medidas = Counter(e.medida for _, e in provisorios if e)
    medida = medidas.most_common(1)[0][0] if medidas else None
    categorias = Counter(norm(p["categoria"]) for p, _ in provisorios if p["categoria"])
    cat_comum = categorias.most_common(1)[0][0] if categorias else ""
    for p, emb in provisorios:
        if emb is None:
            out[p["id"]] = Resultado(False, "baixa", "embalagem não identificada (confirmar à mão)", "", None)
        elif medida and emb.medida != medida:
            out[p["id"]] = Resultado(False, "alta", f"vendido por {emb.medida}, os outros por {medida}", "", emb)
        else:
            confirma = bool(cat_comum) and norm(p["categoria"]) == cat_comum
            out[p["id"]] = Resultado(True, "alta" if confirma or not cat_comum else "baixa",
                                     "" if confirma or not cat_comum else "categoria diferente das outras opções",
                                     "pack" if emb.unidades > 1 else "individual", emb)
    return out
