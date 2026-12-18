import requests
import json
import base64
import unicodedata
import time
import urllib3
import csv
import re
import os
from datetime import datetime
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util import Retry

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# ========================================== Aqui você pode alterar o nome do arquivo JSON de cidades, se necessário

CIDADES = "cidades_capitais.json"

# ========================================== Configuração de saída (JSON + CSV em /output)
OUTPUT_DIR = "output"
NOME_BASE = "vivo_controle_lite"
OPERADORA = "Vivo"
SEGMENTO = "Controle"
PRODUTO = "Vivo Easy Lite"

# ==========================================
# 1. FUNÇÕES AUXILIARES OTIMIZADAS
# ==========================================
def formatar_nome_cidade(nome):
    nfkd = unicodedata.normalize('NFKD', nome)
    # Correção Crítica: Adicionado .replace("'", "") para evitar 'Exceeded 30 redirects'
    return "".join([c for c in nfkd if not unicodedata.combining(c)]).lower().replace(" ", "_").replace("'", "")

def codificar_base64(texto):
    return base64.b64encode(texto.replace(" ", "+").encode('utf-8')).decode('utf-8')

def extrair_acrescimo_base64(b64_str):
    try:
        return int(base64.b64decode(b64_str).decode('utf-8'))
    except Exception:
        return 0

# ==========================================
# 1.1 COLETOR DE SAÍDA (não altera a lógica do scraper)
# ==========================================
class DualWriter:
    """
    Substitui o csv.writer dentro de processar_cidade SEM alterar a lógica.

    A função processar_cidade so interage com o writer atraves de
    writer.writerow([...]). Esta classe implementa exatamente essa interface:
      - repassa a linha para o csv.writer real (comportamento original);
      - alem disso, guarda a mesma linha como dicionario para gerar o JSON.

    Ou seja: a raspagem continua identica; apenas capturamos o que ja era escrito.
    """

    def __init__(self, csv_writer, header, data_extracao):
        self._csv_writer = csv_writer
        self._header = header
        self._data_extracao = data_extracao
        self.registros = []

    def writerow(self, row):
        # 1) comportamento original preservado
        self._csv_writer.writerow(row)

        # 2) captura paralela para o JSON (somente linhas de dados)
        if row == self._header:
            return

        registro = {
            "operadora": OPERADORA,
            "segmento": SEGMENTO,
            "produto": PRODUTO,
            "data_extracao": self._data_extracao,
        }
        for chave, valor in zip(self._header, row):
            registro[chave] = valor
        self.registros.append(registro)

# ==========================================
# 2. CONFIGURAÇÃO DA SESSÃO RESILIENTE
# ==========================================
session = requests.Session()
retries = Retry(
    total=5,
    backoff_factor=3,
    status_forcelist=[403, 429, 500, 502, 503, 504],
    allowed_methods=["GET"]
)
session.mount("https://", HTTPAdapter(max_retries=retries))

TARGET_URL = 'https://vivo.com.br/para-voce/produtos-e-servicos/para-o-celular/easy-lite'

headers = {
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8',
    'Accept-Language': 'pt-BR,pt;q=0.9,en;q=0.8',
    'Connection': 'keep-alive',
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36',
}

cookies_base = {
    '_fbp': 'fb.2.1753712474045.845934311471745823',
    '_ga': 'GA1.1.2133197085.1753712471',
}

# ==========================================
# 3. LÓGICA DE EXTRAÇÃO ISOLADA
# ==========================================
def processar_cidade(cidade, writer, index_str):
    """
    Processa uma única cidade. 
    Retorna True em caso de sucesso, ou False em caso de falha/erro.
    """
    nome_original = cidade['name']
    uf = cidade['uf']
    ddd = str(cidade['ddd'])
    
    nome_formatado = formatar_nome_cidade(nome_original)
    nome_base64 = codificar_base64(nome_original)
    
    cookies_atuais = cookies_base.copy()
    cookies_atuais.update({
        'vivo_pretty_city': nome_base64,
        'vivo_reg_city': nome_formatado,
        'vivo_reg_state': uf,
        'regional': uf,
        'vivo_reg_ddd': ddd,
        '_cs_cvars': f'%7B%221%22%3A%5B%22City%22%2C%22{nome_formatado}%22%5D%2C%222%22%3A%5B%22State%22%2C%22{uf}%22%5D%7D'
    })

    try:
        # Timeout em tupla: (10s para conectar, 15s para ler os dados) evita o travamento infinito
        response = session.get(TARGET_URL, headers=headers, cookies=cookies_atuais, timeout=(10, 15), verify=False)
        
        if response.status_code == 200:
            soup = BeautifulSoup(response.text, 'html.parser')
            cards = soup.find_all('div', class_=lambda c: c and 'card-unique-renderer' in c)
            
            if not cards:
                print(f"⚠️  {index_str} {nome_original} ({uf}) - Nenhum card renderizado pelo servidor.")
                return True # Retorna True pois a requisição funcionou, apenas não há ofertas elegíveis.

            for card in cards:
                # 1. Franquia
                franquia_text = ""
                spans_switch = card.select('.unique-card__switch-bonus-text span')
                if spans_switch:
                    franquia_text = spans_switch[0].get_text(strip=True)
                
                gb_match = re.search(r'(\d+)\s*GB', franquia_text, re.IGNORECASE)
                qtd_gb = gb_match.group(1) if gb_match else "0"
                
                filtro_plano = f"{qtd_gb}GB (Req: Sim)"
                descricao = f"{qtd_gb} GB plano por mês"

                # 2. Bônus
                bonus_desc = ""
                feature_items = card.select('.unique-card__features-item')
                for item in feature_items:
                    title_el = item.select_one('.unique-card__features-title')
                    if title_el and "bônus" in title_el.get_text().lower():
                        desc_el = item.select_one('.unique-card__features-description')
                        if desc_el:
                            bonus_desc = desc_el.get_text(strip=True)
                            break
                
                if not bonus_desc and len(spans_switch) > 1:
                    bonus_desc = spans_switch[1].get_text(strip=True)

                # 3. Preço Base
                fieldset = card.select_one('fieldset.unique-card_radio_button')
                preco_base = 0
                
                if fieldset and fieldset.has_attr('data-oldvalue'):
                    try:
                        preco_base = int(fieldset['data-oldvalue'])
                    except ValueError:
                        preco_base = 0
                else:
                    preco_el = card.select_one('.total-card-price-value')
                    if preco_el:
                        try:
                            preco_base = int(re.sub(r'\D', '', preco_el.get_text(strip=True)))
                        except ValueError:
                            preco_base = 0

                # 4. Anual vs Mensal
                radios = card.select('li.unique-card_radio_button_list')
                
                if radios:
                    for radio in radios:
                        label_el = radio.select_one('label')
                        tipo_label = label_el.get_text(strip=True).lower() if label_el else ""
                        
                        input_el = radio.select_one('input')
                        acrescimo = extrair_acrescimo_base64(input_el['data-value']) if input_el and input_el.has_attr('data-value') else 0
                        
                        preco_mensal_calculado = preco_base + acrescimo
                        tipo_oferta = "Anual" if "anual" in tipo_label else "Mensal"
                        parcelas = 12 if tipo_oferta == "Anual" else 1
                        preco_total = preco_mensal_calculado * parcelas
                        
                        writer.writerow([
                            nome_original, uf, ddd, filtro_plano, tipo_oferta, 
                            preco_mensal_calculado, parcelas, preco_total, descricao, bonus_desc, "Sim"
                        ])
                else:
                    sub_el = card.select_one('.unique-card__subtitulo p')
                    tipo_label = sub_el.get_text(strip=True).lower() if sub_el else "mensal"
                    
                    tipo_oferta = "Anual" if "anual" in tipo_label else "Mensal"
                    parcelas = 12 if tipo_oferta == "Anual" else 1
                    preco_total = preco_base * parcelas
                    
                    writer.writerow([
                        nome_original, uf, ddd, filtro_plano, tipo_oferta, 
                        preco_base, parcelas, preco_total, descricao, bonus_desc, "Sim"
                    ])

            print(f"✅ {index_str} {nome_original} ({uf}) - Dados extraídos.")
            return True

        else:
            print(f"❌ {index_str} Resposta anômala HTTP {response.status_code} em {nome_original}")
            return False

    except Exception as e:
        print(f"❌ {index_str} Falha em {nome_original}: {str(e)}")
        return False

# ==========================================
# 4. LOOP PRINCIPAL E SISTEMA DE RETRY
# ==========================================
def run():
    try:
        with open(CIDADES, 'r', encoding='utf-8') as f:
            cidades = json.load(f)
    except FileNotFoundError:
        print(f"❌ Arquivo '{CIDADES}' não encontrado no diretório atual.")
        return

    header_csv = [
        'Cidade', 'UF', 'DDD', 'Filtro_Plano', 'Tipo_Oferta', 
        'Preco_Mensal', 'Parcelas', 'Preco_Total', 'Descricao', 
        'Bonus', 'Proposta_Ativa'
    ]

    # Pasta de saída e nomes com a data de extração
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    data_extracao = datetime.now().strftime("%Y-%m-%d")
    caminho_csv = os.path.join(OUTPUT_DIR, f"{NOME_BASE}_{data_extracao}.csv")
    caminho_json = os.path.join(OUTPUT_DIR, f"{NOME_BASE}_{data_extracao}.json")

    total_cidades = len(cidades)
    print(f"Iniciando raspagem principal de {total_cidades} cidades...")
    
    cidades_com_erro = []

    with open(caminho_csv, mode='w', newline='', encoding='utf-8') as file:
        csv_writer = csv.writer(file, delimiter=';')
        csv_writer.writerow(header_csv)

        # Writer instrumentado: escreve o CSV igual antes e acumula o JSON
        writer = DualWriter(csv_writer, header_csv, data_extracao)

        # --- PRIMEIRA PASSAGEM ---
        for index, cidade in enumerate(cidades):
            index_str = f"[{index+1}/{total_cidades}]"
            sucesso = processar_cidade(cidade, writer, index_str)
            
            if not sucesso:
                cidades_com_erro.append(cidade)
                
            time.sleep(1.2)

        # --- SEGUNDA PASSAGEM (SISTEMA DE RETRY) ---
        if cidades_com_erro:
            total_erros = len(cidades_com_erro)
            print(f"\n==================================================")
            print(f"🔄 Iniciando retentativa para {total_erros} cidades que falharam...")
            print(f"Aguardando 10 segundos antes de recomeçar para liberar a CDN...")
            print(f"==================================================")
            
            time.sleep(10) # Pausa estendida para esfriar o IP no firewall
            
            cidades_falha_critica = []
            
            for index, cidade in enumerate(cidades_com_erro):
                index_str = f"[RETRY {index+1}/{total_erros}]"
                
                # Aumentamos o delay na retentativa para diminuir a chance de um novo block
                time.sleep(3) 
                
                sucesso = processar_cidade(cidade, writer, index_str)
                if not sucesso:
                    cidades_falha_critica.append(cidade)
            
            if cidades_falha_critica:
                print(f"\n⚠️ As seguintes cidades falharam mesmo após a retentativa:")
                for c in cidades_falha_critica:
                    print(f"  - {c['name']} ({c['uf']})")
        else:
            print("\n🎉 Nenhuma cidade falhou na primeira passagem.")

    # ---- Gravação do JSON com os mesmos dados escritos no CSV ----
    payload = {
        "metadata": {
            "operadora": OPERADORA,
            "segmento": SEGMENTO,
            "produto": PRODUTO,
            "data_extracao": data_extracao,
            "extraido_em": datetime.now().isoformat(timespec="seconds"),
            "url_origem": TARGET_URL,
            "arquivo_cidades": CIDADES,
            "total_cidades": total_cidades,
            "total_registros": len(writer.registros),
            "colunas": header_csv,
        },
        "registros": writer.registros,
    }

    with open(caminho_json, mode='w', encoding='utf-8') as jf:
        json.dump(payload, jf, ensure_ascii=False, indent=2)

    print(f"\n🚀 Processo de raspagem concluído.")
    print(f"   CSV : {os.path.abspath(caminho_csv)}")
    print(f"   JSON: {os.path.abspath(caminho_json)}")
    print(f"   Registros gravados: {len(writer.registros)}")

if __name__ == "__main__":
    run()
