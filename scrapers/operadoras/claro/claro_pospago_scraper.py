#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
claro_pos_scraper.py
====================
Scraper das ofertas Pos-pago da Claro (https://www.claro.com.br/celular/pos)
para inteligencia competitiva (TIM Brasil).

RESUMO DA INVESTIGACAO (base da arquitetura)
--------------------------------------------
1. A pagina e um app Next.js (SSR + hidratacao). Os cards
   ("swiper-wrapper mdn-Swiper-wrapper mdn-CardGroup") sao montados NO CLIENTE;
   no HTML cru a <section card360> vem VAZIA. => nao precisa de navegador.
2. TODOS os dados ja vem no <script id="__NEXT_DATA__">. Caminho:
     props.pageProps.dynamicComponents.body[]  -> component == "card_360"
        -> .data.data[]   (1 item por card de oferta)
3. Localizacao (cidade/UF/DDD) e resolvida no servidor pelo cookie 'clr_hcms'
   e devolvida em props.pageProps.userCitySegment.
4. Ofertas Pos tem "segments":{"data":[]} => NAO sao regionalizadas.
   Logo, o portfolio e NACIONAL e identico nas 27 capitais.
   -> O dataset por capital = portfolio canonico REPLICADO e etiquetado.
5. Conferencia secundaria: tabela estatica #koodari_tabela_1 (mesmos precos).

DESIGN
------
- ClaroPosScraper .......... orquestrador (obter/parsear/expandir/salvar)
- OfertaPos (dataclass) .... schema padronizado de saida
- LocalizacaoStrategy ...... ponto de extensao p/ troca de cidade (Controle/Flex)

Dependencias: requests (somente no modo --live). Parsing usa apenas stdlib.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
from dataclasses import dataclass, asdict
from datetime import datetime
from typing import Dict, List, Optional, Tuple


# ===========================================================================
# Constantes de negocio
# ===========================================================================
URL_POS = "https://www.claro.com.br/celular/pos"
OPERADORA = "claro"
SEGMENTO = "pos-pago"

# 27 capitais -> (UF, DDD). Usado para expandir o portfolio nacional.
CAPITAIS: Dict[str, Tuple[str, str]] = {
    "Rio Branco": ("AC", "68"), "Maceio": ("AL", "82"),
    "Macapa": ("AP", "96"), "Manaus": ("AM", "92"),
    "Salvador": ("BA", "71"), "Fortaleza": ("CE", "85"),
    "Brasilia": ("DF", "61"), "Vitoria": ("ES", "27"),
    "Goiania": ("GO", "62"), "Sao Luis": ("MA", "98"),
    "Cuiaba": ("MT", "65"), "Campo Grande": ("MS", "67"),
    "Belo Horizonte": ("MG", "31"), "Belem": ("PA", "91"),
    "Joao Pessoa": ("PB", "83"), "Curitiba": ("PR", "41"),
    "Recife": ("PE", "81"), "Teresina": ("PI", "86"),
    "Rio de Janeiro": ("RJ", "21"), "Natal": ("RN", "84"),
    "Porto Alegre": ("RS", "51"), "Porto Velho": ("RO", "69"),
    "Boa Vista": ("RR", "95"), "Florianopolis": ("SC", "48"),
    "Sao Paulo": ("SP", "11"), "Aracaju": ("SE", "79"),
    "Palmas": ("TO", "63"),
}

# Headers do request original (modo --live). Ajuste 'clr_hcms' p/ trocar cidade.
HEADERS = {
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,'
              'image/avif,image/webp,image/apng,*/*;q=0.8,'
              'application/signed-exchange;v=b3;q=0.7',
    'Accept-Language': 'en-US,en;q=0.9',
    'Cache-Control': 'no-cache',
    'Pragma': 'no-cache',
    'Referer': 'https://www.claro.com.br/',
    'Sec-Fetch-Dest': 'document',
    'Sec-Fetch-Mode': 'navigate',
    'Sec-Fetch-Site': 'same-origin',
    'Sec-Fetch-User': '?1',
    'Upgrade-Insecure-Requests': '1',
    'User-Agent': 'Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 '
                  '(KHTML, like Gecko) Chrome/149.0.0.0 Mobile Safari/537.36',
    'sec-ch-ua': '"Google Chrome";v="149", "Chromium";v="149", "Not)A;Brand";v="24"',
    'sec-ch-ua-mobile': '?1',
    'sec-ch-ua-platform': '"Android"',
}

# Cole aqui os cookies do seu request (principalmente 'clr_hcms').
COOKIES: Dict[str, str] = {
    'clr_hcms_prehome': 'false',
    'clr_hcms_cities_tooltip': 'true',
}


# ===========================================================================
# Schema de saida
# ===========================================================================
@dataclass
class OfertaPos:
    data_extracao: str
    operadora: str
    segmento: str
    cidade: str
    uf: str
    ddd: str
    regionalizado: str          # "Nao" para Pos (portfolio nacional)
    plano: str
    preco: str                  # "R$ 124,90"
    preco_num: float            # 124.90  (para BI)
    offer_plan_id: str
    selos: str
    armazenamento_nuvem: str
    roaming: str
    beneficios: str
    contratar_url: str
    fonte: str                  # "next_data"


# ===========================================================================
# Estrategia de localizacao (ponto de extensao para Controle/Flex)
# ===========================================================================
class LocalizacaoStrategy:
    """
    Interface para resolver/trocar a cidade da sessao.

    Para o Pos (nacional) nao e necessaria. Quando voce capturar o endpoint
    de troca de cidade (HAR do modal 'Alterar cidade'), implemente aqui o
    metodo aplicar() para forcar cada capital em segmentos regionalizados.
    """

    def aplicar(self, session, cidade: str, uf: str, ddd: str) -> None:  # noqa
        raise NotImplementedError(
            "Troca de cidade ainda nao implementada. "
            "Capture o endpoint de localizacao (HAR) para habilitar."
        )


# ===========================================================================
# Scraper
# ===========================================================================
class ClaroPosScraper:

    def __init__(
        self,
        headers: Optional[dict] = None,
        cookies: Optional[dict] = None,
        localizacao: Optional[LocalizacaoStrategy] = None,
    ):
        self.headers = headers or HEADERS
        self.cookies = cookies or COOKIES
        self.localizacao = localizacao

    # ---------- Entrada de HTML ----------
    def obter_html_live(self) -> str:
        import requests
        print(f"[..] GET {URL_POS}")
        resp = requests.get(
            URL_POS, headers=self.headers, cookies=self.cookies, timeout=30
        )
        resp.raise_for_status()
        return resp.text

    @staticmethod
    def carregar_html(caminho: str) -> str:
        with open(caminho, encoding="utf-8", errors="ignore") as f:
            return f.read()

    # ---------- Parsing ----------
    @staticmethod
    def _extrair_next_data(html: str) -> dict:
        m = re.search(
            r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>',
            html, re.S,
        )
        if not m:
            raise ValueError("__NEXT_DATA__ nao encontrado no HTML.")
        return json.loads(m.group(1))

    @staticmethod
    def _city_segment(nd: dict) -> dict:
        return (nd.get("props", {})
                  .get("pageProps", {})
                  .get("userCitySegment", {})) or {}

    @staticmethod
    def _encontrar_card_360(nd: dict) -> Optional[dict]:
        body = (nd.get("props", {})
                  .get("pageProps", {})
                  .get("dynamicComponents", {})
                  .get("body", []))
        for comp in body:
            if comp.get("component") == "card_360":
                return comp
        return None

    @staticmethod
    def _preco_para_float(preco: str) -> float:
        m = re.search(r"(\d+(?:\.\d{3})*,\d{2})", preco or "")
        if not m:
            return 0.0
        return float(m.group(1).replace(".", "").replace(",", "."))

    @staticmethod
    def _detalhes_labels(detail: list) -> List[str]:
        itens = []
        for d in detail or []:
            label = ((d or {}).get("label") or "").strip()
            if label and not label.endswith(":"):     # ignora cabecalhos
                itens.append(label)
        return itens

    @staticmethod
    def _por_prefixo(detalhes: List[str], prefixo: str) -> str:
        for d in detalhes:
            if d.lower().startswith(prefixo.lower()):
                return d.split(":", 1)[-1].strip() if ":" in d else d
        return ""

    def _ofertas_canonicas(self, card: dict) -> List[dict]:
        """Extrai as ofertas canonicas (sem etiqueta de cidade).

        Robusto a campos que vem como null no JSON
        (chips, heading, price, button, url, itens de detail).
        """
        canonicos = []
        for c in ((card.get("data") or {}).get("data") or []):
            c = c or {}
            nome = ((c.get("heading") or {}).get("children") or "").strip()

            preco, offer_plan_id, contratar_url = "", "", ""
            acoes = c.get("actions") or []
            if acoes:
                acao = acoes[0] or {}
                preco = ((acao.get("price") or {}).get("price") or "").strip()
                botoes = acao.get("button") or []
                if botoes:
                    contratar_url = (botoes[0] or {}).get("url") or ""
                    mid = re.search(r"offerPlanId=(\d+)", contratar_url)
                    offer_plan_id = mid.group(1) if mid else ""

            chips = [(ch or {}).get("children") or "" for ch in (c.get("chips") or [])]
            detalhes = self._detalhes_labels(c.get("detail"))

            canonicos.append({
                "plano": nome,
                "preco": preco,
                "preco_num": self._preco_para_float(preco),
                "offer_plan_id": offer_plan_id,
                "selos": " | ".join([x for x in chips if x]),
                "armazenamento_nuvem": (
                    self._por_prefixo(detalhes, "Google One")
                    or next((d for d in detalhes if "iCloud" in d), "")
                ),
                "roaming": self._por_prefixo(detalhes, "Roaming"),
                "beneficios": " | ".join(detalhes),
                "contratar_url": contratar_url,
            })
        return canonicos

    # ---------- Conferencia (tabela estatica) ----------
    @staticmethod
    def conferir_tabela(html: str) -> List[Tuple[str, str]]:
        m = re.search(r'<table id="koodari_tabela_1">(.*?)</table>', html, re.S)
        if not m:
            return []
        bloco = m.group(1)
        thead = re.search(r"<thead>(.*?)</thead>", bloco, re.S)
        heads = [re.sub(r"<[^>]+>", "", h).strip()
                 for h in re.findall(r"<th[^>]*>(.*?)</th>", thead.group(1), re.S)]
        planos = [h for h in heads if h][1:]           # remove 'Caracteristicas'
        tbody = re.search(r"<tbody>(.*?)</tbody>", bloco, re.S)
        primeira = re.search(r"<tr>(.*?)</tr>", tbody.group(1), re.S)
        precos = re.findall(
            r'koodari-tabela-cell-text">([^<]*)</span>', primeira.group(1)
        )[:len(planos)]
        return list(zip(planos, [p.strip() for p in precos]))

    # ---------- Expansao para as 27 capitais ----------
    def expandir_capitais(self, canonicos: List[dict]) -> List[OfertaPos]:
        data_extracao = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        ofertas: List[OfertaPos] = []
        for cidade, (uf, ddd) in CAPITAIS.items():
            for base in canonicos:
                ofertas.append(OfertaPos(
                    data_extracao=data_extracao,
                    operadora=OPERADORA,
                    segmento=SEGMENTO,
                    cidade=cidade,
                    uf=uf,
                    ddd=ddd,
                    regionalizado="Nao",           # Pos e nacional
                    plano=base["plano"],
                    preco=base["preco"],
                    preco_num=base["preco_num"],
                    offer_plan_id=base["offer_plan_id"],
                    selos=base["selos"],
                    armazenamento_nuvem=base["armazenamento_nuvem"],
                    roaming=base["roaming"],
                    beneficios=base["beneficios"],
                    contratar_url=base["contratar_url"],
                    fonte="next_data",
                ))
        return ofertas

    # ---------- Pipeline ----------
    def coletar(self, html: str) -> Tuple[dict, List[dict]]:
        nd = self._extrair_next_data(html)
        cidade = self._city_segment(nd)
        card = self._encontrar_card_360(nd)
        if not card:
            raise ValueError("Componente card_360 nao encontrado.")
        canonicos = self._ofertas_canonicas(card)
        return cidade, canonicos

    def executar(self, html: str, expandir: bool = True) -> List[OfertaPos]:
        cidade_resp, canonicos = self.coletar(html)
        self._relatar(html, cidade_resp, canonicos)
        if expandir:
            return self.expandir_capitais(canonicos)
        # sem expandir: etiqueta com a cidade da propria resposta
        return self.expandir_para_cidade(
            canonicos,
            cidade_resp.get("name", ""),
            cidade_resp.get("uf", ""),
            cidade_resp.get("ddd", ""),
        )

    def expandir_para_cidade(self, canonicos, cidade, uf, ddd) -> List[OfertaPos]:
        data_extracao = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        return [OfertaPos(
            data_extracao=data_extracao, operadora=OPERADORA, segmento=SEGMENTO,
            cidade=cidade, uf=uf, ddd=ddd, regionalizado="Nao",
            fonte="next_data", **base,
        ) for base in canonicos]

    # ---------- Relatorio / validacao ----------
    def _relatar(self, html, cidade_resp, canonicos) -> None:
        print("\n=== LOCALIZACAO DA RESPOSTA ===")
        print(f"Cidade: {cidade_resp.get('name')} / {cidade_resp.get('uf')} "
              f"(DDD {cidade_resp.get('ddd')})")

        print(f"\n=== OFERTAS CANONICAS (card_360): {len(canonicos)} ===")
        for o in canonicos:
            print(f"  {o['plano']:8s} | {o['preco']:10s} | "
                  f"oid={o['offer_plan_id'] or '-':6s} | {o['selos']}")

        conf = self.conferir_tabela(html)
        print(f"\n=== CONFERENCIA (tabela estatica): {len(conf)} ===")

        # Rotulo normalizado distingue a variante GeForce (ha dois '50GB').
        def _rotulo(plano: str, selos: str) -> str:
            base = plano.replace(" GeForce", "").strip()
            return f"{base} GeForce" if "geforce" in selos.lower() else base

        precos_card = {_rotulo(o["plano"], o["selos"]): o["preco"] for o in canonicos}
        divergencias = 0
        for plano, preco in conf:
            match = precos_card.get(plano.strip())
            ok = "OK" if match == preco else "DIVERGENTE"
            if match is not None and match != preco:
                divergencias += 1
            print(f"  {plano:14s} | {preco:10s} | {ok}")
        if divergencias:
            print(f"[!] ATENCAO: {divergencias} divergencia(s) card_360 x tabela.")
        else:
            print("[OK] card_360 e tabela estatica batem 100%.")

    # ---------- Persistencia ----------
    @staticmethod
    def salvar(ofertas: List[OfertaPos], prefixo="claro_pos_ofertas",
               pasta="output") -> Tuple[str, str]:
        if not ofertas:
            raise ValueError("Nenhuma oferta para salvar.")
        os.makedirs(pasta, exist_ok=True)
        stamp = datetime.now().strftime("%Y-%m-%d")
        json_path = os.path.join(pasta, f"{prefixo}_{stamp}.json")
        csv_path = os.path.join(pasta, f"{prefixo}_{stamp}.csv")

        registros = [asdict(o) for o in ofertas]
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(registros, f, ensure_ascii=False, indent=2)

        campos = list(registros[0].keys())
        with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=campos)
            w.writeheader()
            w.writerows(registros)

        print(f"\n[OK] JSON salvo em: {json_path}  ({len(registros)} linhas)")
        print(f"[OK] CSV  salvo em: {csv_path}")
        return json_path, csv_path


# ===========================================================================
# CLI
# ===========================================================================
def main():
    ap = argparse.ArgumentParser(description="Scraper Claro Pos-pago (TIM CI)")
    ap.add_argument("--input", help="HTML ja salvo (ex.: pos.html)")
    ap.add_argument("--live", action="store_true", help="Buscar a pagina ao vivo")
    ap.add_argument("--sem-expandir", action="store_true",
                    help="Nao replicar nas 27 capitais; usa a cidade da resposta")
    args = ap.parse_args()

    if not args.input and not args.live:
        ap.error("Informe --input <arquivo.html> ou --live")

    scraper = ClaroPosScraper()
    html = (scraper.obter_html_live() if args.live
            else ClaroPosScraper.carregar_html(args.input))

    ofertas = scraper.executar(html, expandir=not args.sem_expandir)
    scraper.salvar(ofertas)


if __name__ == "__main__":
    main()
