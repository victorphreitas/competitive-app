"""
vivo_parser.py
---------------
Parser (extração) dos cards de plano dentro do container
`div.container.glider-container` (componente `unique-card-container-component`)
da página de Planos Vivo Controle.

Desacoplado do download: recebe HTML (str) e devolve lista de dicts.
Assim o mesmo parser serve para HTML vindo de requests, de arquivo salvo,
ou de um browser headless.

TOGGLE (switch "+10 GB por R$5")
--------------------------------
Cada card tem um switch (span.unique-card__switch-input--checkmark) que, ao ser
clicado, muda o preço e os GB. A mecânica é 100% determinística a partir dos
data-attributes do container `.unique-card__switch-container[data-price-bonus]`:

  - Estado OFF (base, o que vem renderizado/visível no frontend):
        gb    = header (ex.: "46 GB")  == franquia + bônus
        preco = data-original-price    (ex.: 59)
        offer = offer do botão CTA (a.btn-assign)  -> checkout do plano base
  - Estado ON (toggle clicado):
        gb    = gb_base + data-gb-bonus (base64 -> ex.: 10)
        preco = preco_base + data-price-bonus (base64 -> ex.: 5)
        offer = offer do data-external-link-url do switch -> checkout com bônus

O parser expõe os dois estados em `variacoes_toggle` (off/on).
"""

import base64
import json
import re
from urllib.parse import urlparse, parse_qs

from bs4 import BeautifulSoup


def _txt(node):
    """Texto limpo de um nó (colapsa espaços/quebras)."""
    if node is None:
        return None
    return re.sub(r"\s+", " ", node.get_text(" ", strip=True)).strip() or None


def _b64_to_int(value):
    """data-price-bonus / data-gb-bonus vêm em base64 (ex.: 'NQ==' -> 5)."""
    if not value:
        return None
    try:
        return int(base64.b64decode(value).decode("utf-8").strip())
    except Exception:
        return None


def _offer_from_url(url):
    """Extrai o parâmetro ?offer=XXXX de uma URL de checkout."""
    if not url:
        return None
    try:
        qs = parse_qs(urlparse(url).query)
        return (qs.get("offer") or [None])[0]
    except Exception:
        return None


def _first_int(text):
    """Primeiro inteiro em um texto (ex.: '46 GB' -> 46)."""
    if text is None:
        return None
    m = re.search(r"\d+", str(text))
    return int(m.group()) if m else None


def parse_card(card):
    """Extrai todos os dados de um único `div.unique-card`."""
    data = {}

    # --- Identificação / cabeçalho -------------------------------------
    data["plano"] = _txt(card.select_one(".unique-card__plan"))
    data["internet_destaque"] = _txt(
        card.select_one(".unique-card__header-benefit-text-big")
    )

    # Tag/etiqueta (ex.: "Melhor oferta") — só existe em alguns cards
    label = card.select_one(".unique-card__label")
    if label:
        for sr in label.select(".sr-only"):
            sr.extract()
        data["etiqueta"] = _txt(label)
    else:
        data["etiqueta"] = None

    # --- Preço base -----------------------------------------------------
    price = card.select_one(".total-card-price-value")
    data["preco"] = None
    if price:
        data["preco"] = price.get("data-original-price") or _txt(price)

    # --- CTA (botão contratar) = oferta do estado OFF -------------------
    cta = card.select_one("a.btn-assign")
    data["cta_url"] = cta.get("href") if cta else None
    data["oferta_principal"] = _offer_from_url(data["cta_url"])

    # --- Franquia + bônus (lista de checks) -----------------------------
    data["composicao_internet"] = [
        _txt(li) for li in card.select(
            ".unique-card__switch-list li .unique-card__switch-bonus-text"
        )
    ]

    # --- Serviços co-branded em destaque (Netflix, Gemini, etc.) --------
    data["destaques_cobranded"] = [
        _txt(p) for p in card.select(".unique-card__features-cobranded-title")
    ]

    # --- TOGGLE (+10 GB por R$5): simulação dos dois estados ------------
    switch = card.select_one(".unique-card__switch-container[data-price-bonus]")
    data["bonus_opcional"] = None
    data["variacoes_toggle"] = None
    if switch:
        gb_bonus = _b64_to_int(switch.get("data-gb-bonus"))
        price_bonus = _b64_to_int(switch.get("data-price-bonus"))
        offer_on = _offer_from_url(switch.get("data-external-link-url"))
        offer_off = data["oferta_principal"]

        gb_base = _first_int(data["internet_destaque"])
        preco_base = _first_int(data["preco"])

        data["bonus_opcional"] = {
            "descricao": _txt(card.select_one(".unique-card__switch-input--text span")),
            "gb_adicional": gb_bonus,
            "preco_adicional": price_bonus,
            # data-startdisabled: estado inicial do checkbox no HTML.
            # Observação: a CTA visível (btn-assign) aponta sempre para a oferta
            # OFF, ou seja, o estado renderizado/visível é o base (off).
            "start_state_raw": switch.get("data-startdisabled"),
        }

        data["variacoes_toggle"] = {
            "off": {
                "descricao": "Base (toggle desligado)",
                "gb": gb_base,
                "preco": preco_base,
                "offer": offer_off,
                "checkout_url": data["cta_url"],
            },
            "on": {
                "descricao": "Com +{} GB por +R${} (toggle ligado)".format(
                    gb_bonus, price_bonus
                ),
                "gb": (gb_base + gb_bonus) if (gb_base is not None and gb_bonus is not None) else None,
                "preco": (preco_base + price_bonus) if (preco_base is not None and price_bonus is not None) else None,
                "offer": offer_on,
                "checkout_url": switch.get("data-external-link-url"),
            },
        }

    # --- Código RGC (condições da oferta) -------------------------------
    rgc = card.select_one("a[data-code-rgc]")
    data["codigo_oferta_rgc"] = rgc.get("data-code-rgc") if rgc else None

    # --- ID interno do card (data-settings) -----------------------------
    data["card_id"] = None
    data["exclusive_offer"] = None
    if card.has_attr("data-settings"):
        try:
            settings = json.loads(card["data-settings"])
            data["card_id"] = settings.get("id") or None
            data["exclusive_offer"] = settings.get("exclusiveOffer")
        except Exception:
            pass

    # --- Detalhes (bloco <details> "Mais detalhes") ---------------------
    detalhes = []
    for item in card.select(".unique-card__gray-box .unique-card__features-item"):
        titulo = _txt(item.select_one(".unique-card__features-title"))
        desc = _txt(item.select_one(".unique-card__features-description"))
        icones = [
            ic.get("data-name") or _txt(ic)
            for ic in item.select(".unique-card__features-icons__icon")
        ]
        icones = [i for i in icones if i]
        detalhes.append({"titulo": titulo, "descricao": desc, "apps": icones or None})
    data["detalhes"] = detalhes or None

    return data


def parse_cards(html):
    """
    Recebe o HTML completo da página e devolve a lista de cards do container
    `div.container.glider-container`.
    """
    soup = BeautifulSoup(html, "lxml")

    container = soup.select_one(
        "div.container.glider-container[data-controller='card-unico']"
    ) or soup.select_one("div.container.glider-container")

    if container is None:
        return []

    cards = []
    for renderer in container.select(".card-unique-renderer"):
        card = renderer.select_one(".unique-card")
        # slots vazios (algumas cidades têm menos cards) -> ignora
        if card is None or card.select_one(".unique-card__plan") is None:
            continue
        cards.append(parse_card(card))
    return cards


if __name__ == "__main__":
    import sys

    path = sys.argv[1] if len(sys.argv) > 1 else "/mnt/user-data/uploads/response.html"
    with open(path, encoding="utf-8") as fh:
        html = fh.read()
    result = parse_cards(html)
    print(f"Cards encontrados: {len(result)}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
