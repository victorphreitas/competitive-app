#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
baixar_pos.py
=============
Baixa o HTML da pagina Pos-pago da Claro e ATUALIZA o arquivo pos.html.

E a traducao 1:1 do curl capturado no navegador. Nao faz parsing:
a unica responsabilidade e trazer o HTML fresco para o disco.

USO
---
  # baixa e sobrescreve pos.html
  python baixar_pos.py

  # baixa para outro arquivo
  python baixar_pos.py --output pos_maceio.html

  # usa um cookie clr_hcms diferente (troca a cidade)
  python baixar_pos.py --clr-hcms "6dd708ca...bd"

  # guarda tambem uma copia datada em raw_html/ (auditoria)
  python baixar_pos.py --historico

FLUXO COMPLETO
--------------
  python baixar_pos.py && python claro_pospago_scrapper.py --input pos.html

Dependencia: requests  ->  pip install requests
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
from datetime import datetime

try:
    import requests
except ImportError:
    raise SystemExit("[X] Falta a biblioteca 'requests'. Instale com: pip install requests")


URL_POS = "https://www.claro.com.br/celular/pos"
ARQUIVO_PADRAO = "pos.html"
PASTA_HISTORICO = "raw_html"

# Cookie que define a cidade no SERVIDOR.
# Valor capturado no navegador (Rio de Janeiro / RJ - DDD 21).
# Quando expirar, recapture no DevTools > Application > Cookies.
CLR_HCMS = (
    "70ed017a07b73c037f3f260b26c1a876:"
    "fb2c81e3a646a9961f15966aaa693de36e5e7397ce37d2e4920bcb8b3a729103"
    "cb6fb65b13118cbb8960276601c33e5f84424bba20c8b84f1b0c4fbd4d66e585"
    "b9fc65a134cd1f82e93f97f23dc812bc0b1b025ec51fe8e6146f30e1094a1379"
    "7af70f62c457626c5d01511f20d59bc4d91d9f040f822ce4b0a21e3019d1bfdd"
    "08b24023d8ebdafa34af5398003740ccd31f047edd4fd92740cacf25dcecc959"
    "d4778cfca16a8c93f183911ffbd396b39fcb4ab9b44b0928e1923e87050cf49b"
    "f8f06320bd2ff44f3bf36e556de0e95f14131288059a911ee17fb2e7267dc9140d"
)

HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,"
              "image/avif,image/webp,image/apng,*/*;q=0.8,"
              "application/signed-exchange;v=b3;q=0.7",
    "Accept-Language": "en-US,en;q=0.9,pt-BR;q=0.8,pt;q=0.7",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Connection": "keep-alive",
    "Referer": "https://www.claro.com.br/",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "same-origin",
    "Sec-Fetch-User": "?1",
    "Upgrade-Insecure-Requests": "1",
    "User-Agent": "Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/149.0.0.0 Mobile Safari/537.36",
    "sec-ch-ua": '"Microsoft Edge";v="149", "Chromium";v="149", "Not)A;Brand";v="24"',
    "sec-ch-ua-mobile": "?1",
    "sec-ch-ua-platform": '"Android"',
}

COOKIES_BASE = {
    "clr_hcms_prehome": "false",
    "clr_hcms_cities_tooltip": "true",
}


def ler_cookie_arquivo(caminho: str) -> str:
    """Le o clr_hcms de um arquivo (valor puro ou string completa de cookies)."""
    if not os.path.isfile(caminho):
        raise SystemExit(f"[X] Arquivo de cookie nao encontrado: {caminho}")
    with open(caminho, encoding="utf-8") as f:
        conteudo = f.read().strip()
    m = re.search(r"clr_hcms=([^;\s]+)", conteudo)
    return m.group(1) if m else conteudo


def validar_html(html: str) -> tuple[bool, str]:
    """
    Confere se o HTML baixado serve para o scraper.
    Retorna (ok, mensagem).
    """
    if "__NEXT_DATA__" not in html:
        return False, "__NEXT_DATA__ ausente (pagina bloqueada, redirecionada ou mudou)"
    if '"component":"card_360"' not in html.replace(" ", ""):
        return False, "componente card_360 ausente no __NEXT_DATA__"
    return True, "estrutura esperada encontrada"


def extrair_cidade(html: str) -> str:
    """Le a cidade que o servidor resolveu, so para log."""
    m = re.search(
        r'"userCitySegment":\s*\{[^}]*?"name":\s*"([^"]+)"[^}]*?"uf":\s*"([^"]+)"',
        html, re.S,
    )
    if m:
        return f"{m.group(1)} / {m.group(2)}"
    m = re.search(r'"name":\s*"([^"]+)",\s*"uf":\s*"([^"]+)"', html)
    return f"{m.group(1)} / {m.group(2)}" if m else "nao identificada"


def baixar(clr_hcms: str, timeout: int = 30) -> str:
    cookies = dict(COOKIES_BASE)
    if clr_hcms:
        cookies["clr_hcms"] = clr_hcms.strip()

    print(f"[..] GET {URL_POS}")
    print(f"[..] cookie clr_hcms: {'presente' if clr_hcms else 'AUSENTE (cidade default)'}")

    resp = requests.get(URL_POS, headers=HEADERS, cookies=cookies, timeout=timeout)
    resp.raise_for_status()
    resp.encoding = resp.encoding or "utf-8"

    tamanho = f"{len(resp.text):,}".replace(",", ".")
    print(f"[OK] HTTP {resp.status_code} | {tamanho} caracteres")
    return resp.text


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Baixa o HTML da pagina Claro Pos-pago e atualiza pos.html",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Fluxo completo:\n"
            "  python baixar_pos.py && python claro_pospago_scrapper.py --input pos.html\n"
        ),
    )
    ap.add_argument("--output", "-o", default=ARQUIVO_PADRAO,
                    help=f"Arquivo de saida (default: {ARQUIVO_PADRAO})")
    ap.add_argument("--clr-hcms", dest="clr_hcms",
                    help="Sobrescreve o cookie clr_hcms (troca a cidade)")
    ap.add_argument("--cookie-file",
                    help="Arquivo com o cookie clr_hcms")
    ap.add_argument("--historico", action="store_true",
                    help=f"Salva tambem uma copia datada em {PASTA_HISTORICO}/")
    ap.add_argument("--sem-backup", action="store_true",
                    help="Nao gera o .bak do arquivo anterior")
    ap.add_argument("--timeout", type=int, default=30, help="Timeout em segundos")
    args = ap.parse_args()

    clr_hcms = args.clr_hcms or (
        ler_cookie_arquivo(args.cookie_file) if args.cookie_file else CLR_HCMS
    )

    # 1. Baixa
    try:
        html = baixar(clr_hcms, timeout=args.timeout)
    except requests.exceptions.RequestException as e:
        print(f"[X] Falha na requisicao: {type(e).__name__}: {e}", file=sys.stderr)
        return 1

    # 2. Valida ANTES de sobrescrever o arquivo bom
    ok, msg = validar_html(html)
    if not ok:
        ruim = f"{args.output}.invalido"
        with open(ruim, "w", encoding="utf-8") as f:
            f.write(html)
        print(f"[X] HTML invalido: {msg}", file=sys.stderr)
        print(f"[!] {args.output} NAO foi alterado. Resposta salva em: {ruim}",
              file=sys.stderr)
        return 1

    print(f"[OK] Validacao: {msg}")
    print(f"[OK] Cidade resolvida pelo servidor: {extrair_cidade(html)}")

    # 3. Backup do anterior
    if os.path.isfile(args.output) and not args.sem_backup:
        shutil.copy2(args.output, f"{args.output}.bak")
        print(f"[OK] Backup do anterior: {args.output}.bak")

    # 4. Grava
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"[OK] Arquivo atualizado: {args.output}")

    # 5. Copia historica
    if args.historico:
        os.makedirs(PASTA_HISTORICO, exist_ok=True)
        stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        destino = os.path.join(PASTA_HISTORICO, f"pos_{stamp}.html")
        shutil.copy2(args.output, destino)
        print(f"[OK] Copia historica: {destino}")

    print("\n[>] Agora rode: python claro_pospago_scrapper.py --input " + args.output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
