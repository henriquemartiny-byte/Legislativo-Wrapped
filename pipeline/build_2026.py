#!/usr/bin/env python3
"""
Legislativo Wrapped — Pipeline Determinístico de Dados Abertos (Câmara + Senado)
================================================================================
Extrai, cruza e audita estatisticamente despesas (CEAP/CEAPS), assessores de
gabinete e proposições legislativas (PL, PEC, PLP) usando apenas a biblioteca
padrão do Python 3 (zero dependências externas).

Gera saída otimizada para web estática (Vercel):
  - public/data/summary.json          (resumo leve para carregamento inicial)
  - public/data/parl/{key}.json       (dossiê completo sob demanda por parlamentar)

Uso:
  python pipeline/build_2026.py --ano 2026
  python pipeline/build_2026.py --ano 2026 --use-cache
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import re
import statistics
import sys
import unicodedata
import urllib.error
import urllib.request
import zipfile
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any

# Garantir saída UTF-8 no Windows
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT_DIR = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT_DIR / "data_raw"
PUBLIC_DIR = ROOT_DIR / "public"
DATA_DIR = PUBLIC_DIR / "data"
PARL_DIR = DATA_DIR / "parl"

BRT = timezone(timedelta(hours=-3))
USER_AGENT = "LegislativoWrapped/2.0 (DadosAbertosCivicos)"

# Referência legal do subsídio parlamentar (Decreto Legislativo nº 172/2022)
# Vigente a partir de fev/2025: R$ 46.366,19/mês * 13 (12 meses + 13º) = R$ 602.760,47/ano (bruto)
SUBSIDIO_ANUAL_REF = 602760.47

# Estimativa conservadora média anual por cargo em comissão (apenas referência, marcada como estimativa)
EST_SALARIO_MENSAL_CAMARA = 8500.0   # Média aproximada SP (verba de gabinete ~R$ 133k/mês p/ até 25 SPs)
EST_SALARIO_MENSAL_SENADO = 11500.0  # Média aproximada AP/APJ/APS no Senado

UFS_VALIDAS = {
    "AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO", "MA", "MG", "MS",
    "MT", "PA", "PB", "PE", "PI", "PR", "RJ", "RN", "RO", "RR", "RS", "SC",
    "SE", "SP", "TO",
}

# Regras regulamentares separadas estritamente por Casa e categoria
REGRAS_LEGAIS = {
    # --- CÂMARA DOS DEPUTADOS (Ato da Mesa nº 43/2009) ---
    "camara:divulgacao": {
        "casa": "Câmara dos Deputados",
        "norma": "Ato da Mesa da Câmara nº 43/2009 — Divulgação da Atividade Parlamentar",
        "nota": "Cobre produção de vídeos, gráficos, impulsionamento e prestação de contas do mandato. É vedada promoção eleitoral ou partidária. O TCU recomenda comprovação material da entrega dos serviços.",
    },
    "camara:combustiveis": {
        "casa": "Câmara dos Deputados",
        "norma": "Ato da Mesa da Câmara nº 43/2009 — Combustíveis e Lubrificantes",
        "nota": "Sujeita a subcota mensal específica na Câmara. Recibos concentrados em um único valor elevado costumam refletir faturamento mensal acumulado em posto conveniado e podem ser conferidos no documento fiscal.",
    },
    "camara:locacao_veiculos": {
        "casa": "Câmara dos Deputados",
        "norma": "Ato da Mesa da Câmara nº 43/2009 — Locação ou Fretamento de Veículos",
        "nota": "A Câmara define subcota mensal própria para locação de automóveis. Valores elevados no recibo único podem indicar contratos mensais de frota, veículos blindados ou fretamento aéreo/marítimo.",
    },
    "camara:passagens": {
        "casa": "Câmara dos Deputados",
        "norma": "Ato da Mesa da Câmara nº 43/2009 — Passagens Aéreas",
        "nota": "Destina-se a deslocamentos vinculados ao exercício parlamentar. Recibos altos geralmente decorrem de emissões em cima da hora, múltiplos trechos ou reembolsos acumulados no mesmo documento.",
    },
    "camara:consultoria": {
        "casa": "Câmara dos Deputados",
        "norma": "Ato da Mesa da Câmara nº 43/2009 — Consultorias, Pesquisas e Trabalhos Técnicos",
        "nota": "Permite contratação de estudos técnicos ligados ao mandato. Recomenda-se verificar a compatibilidade do escopo e a entrega técnica no documento digitalizado.",
    },
    "camara:escritorio": {
        "casa": "Câmara dos Deputados",
        "norma": "Ato da Mesa da Câmara nº 43/2009 — Manutenção de Escritório de Apoio",
        "nota": "Cobre aluguel, condomínio, energia, internet e manutenção de escritório político no estado de origem do deputado.",
    },
    "camara:hospedagem_alimentacao": {
        "casa": "Câmara dos Deputados",
        "norma": "Ato da Mesa da Câmara nº 43/2009 — Hospedagem e Alimentação",
        "nota": "Cobre exclusivamente despesas do próprio parlamentar (vedado custeio de terceiros na alimentação). Valores acima da mediana costumam refletir diárias acumuladas em viagens oficiais.",
    },
    "camara:geral": {
        "casa": "Câmara dos Deputados",
        "norma": "Ato da Mesa da Câmara nº 43/2009 — Regulamento da CEAP",
        "nota": "A Cota para o Exercício da Atividade Parlamentar (CEAP) reembolsa despesas estritamente ligadas ao mandato. Uma nota fora da mediana indica desvio estatístico, não presunção de irregularidade.",
    },
    # --- SENADO FEDERAL (Ato da Comissão Diretora nº 3/2018) ---
    "senado:divulgacao": {
        "casa": "Senado Federal",
        "norma": "Ato da Comissão Diretora do Senado nº 3/2018 — Divulgação da Atividade Parlamentar (CEAPS)",
        "nota": "Cobre comunicação institucional e prestação de contas do mandato senatorial, vedada propaganda eleitoral. Valores acima da mediana indicam contratos de maior porte ou faturamento consolidado.",
    },
    "senado:locomocao_hospedagem": {
        "casa": "Senado Federal",
        "norma": "Ato da Comissão Diretora do Senado nº 3/2018 — Locomoção, Hospedagem, Alimentação e Combustíveis (CEAPS)",
        "nota": "No Senado, esta rubrica agrupa despesas distintas (locação de veículos, hospedagens, combustível e alimentação). Valores altos podem refletir contratos mensais de locação ou hospedagens prolongadas.",
    },
    "senado:passagens": {
        "casa": "Senado Federal",
        "norma": "Ato da Comissão Diretora do Senado nº 3/2018 — Passagens Aéreas, Aquáticas e Terrestres (CEAPS)",
        "nota": "Cobre deslocamentos do senador e servidores comissionados vinculados ao gabinete no exercício do mandato.",
    },
    "senado:consultoria": {
        "casa": "Senado Federal",
        "norma": "Ato da Comissão Diretora do Senado nº 3/2018 — Contratação de Consultorias e Serviços Técnicos (CEAPS)",
        "nota": "Permite contratação de estudos, assessorias jurídicas/técnicas e pesquisas vinculadas à atividade parlamentar no Senado.",
    },
    "senado:escritorio": {
        "casa": "Senado Federal",
        "norma": "Ato da Comissão Diretora do Senado nº 3/2018 — Aluguel e Manutenção de Escritório Político (CEAPS)",
        "nota": "Cobre locação de imóveis, taxas e custeio de escritórios de apoio nos estados representados pelo senador.",
    },
    "senado:geral": {
        "casa": "Senado Federal",
        "norma": "Ato da Comissão Diretora do Senado nº 3/2018 — Regulamento da CEAPS",
        "nota": "A Cota para o Exercício da Atividade Parlamentar dos Senadores (CEAPS) reembolsa despesas vinculadas ao mandato. Atipicidade estatística não equivale a irregularidade.",
    },
}

# Heurística transparente para classificação de projetos simbólicos
SIMBOLICO_PATTERNS = [
    r"\binstitui o dia\b",
    r"\binstitui a semana\b",
    r"\binstitui o m[eê]s\b",
    r"\binstitui o ano nacional\b",
    r"\bcapital nacional\b",
    r"\bpatrono\b|\bpatrona\b",
    r"\blivro dos her[oó]is\b",
    r"\bdenomina\b.{0,50}\b(rodovia|ponte|viaduto|aeroporto|trecho|br-\d+|pra[çc]a|edif[ií]cio)\b",
    r"\bd[aá] nova denomina[çc][aã]o\b",
    r"\bd[aá] o nome de\b",
    r"\bconfere o t[ií]tulo de\b",
    r"\breconhece como manifesta[çc][aã]o da cultura nacional\b",
    r"\bdeclara de utilidade p[uú]blica\b",
    r"\bferiado nacional\b",
]
SIMBOLICO_RE = re.compile("|".join(SIMBOLICO_PATTERNS), re.IGNORECASE)


def normalize_text(s: str) -> str:
    if not s:
        return ""
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"[^a-zA-Z0-9\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip().lower()


def clean_str(s: Any) -> str:
    if s is None:
        return ""
    return re.sub(r"\s+", " ", str(s)).strip()


def parse_brl_float(val: Any) -> float:
    if val is None or val == "":
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace("R$", "").strip()
    if not s:
        return 0.0
    # Se tiver vírgula como separador decimal (formato PT-BR)
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return 0.0


def map_regra_id(casa: str, rubrica: str) -> str:
    r = normalize_text(rubrica)
    if casa == "Câmara dos Deputados":
        if "divulgac" in r:
            return "camara:divulgacao"
        if "combustiv" in r or "lubrific" in r:
            return "camara:combustiveis"
        if "locacao" in r or "fretamento" in r or "veiculo" in r or "aeronave" in r:
            return "camara:locacao_veiculos"
        if "passag" in r or "aerea" in r:
            return "camara:passagens"
        if "consultoria" in r or "pesquisa" in r or "tecnico" in r:
            return "camara:consultoria"
        if "escritorio" in r:
            return "camara:escritorio"
        if "hospedag" in r or "alimentac" in r:
            return "camara:hospedagem_alimentacao"
        return "camara:geral"
    else:
        if "divulgac" in r:
            return "senado:divulgacao"
        if "locomoc" in r or "hospedag" in r or "combustiv" in r or "alimentac" in r:
            return "senado:locomocao_hospedagem"
        if "passag" in r:
            return "senado:passagens"
        if "consultoria" in r or "assessoria" in r or "pesquisa" in r or "tecnico" in r:
            return "senado:consultoria"
        if "aluguel" in r or "escritorio" in r or "imovel" in r:
            return "senado:escritorio"
        return "senado:geral"


def infer_tema_from_ementa(ementa: str) -> str:
    e = normalize_text(ementa)
    if SIMBOLICO_RE.search(ementa or ""):
        return "Homenagens e Datas Comemorativas"
    rules = [
        ("Saúde", ["saude", "sus", "hospital", "medicamento", "vacina", "medico", "enferm", "doenca", "cancer", "autismo", "psicolog"]),
        ("Educação", ["educac", "escola", "universid", "ensino", "professor", "estudante", "enem", "fies", "prouni", "creche"]),
        ("Segurança Pública e Justiça", ["codigo penal", "crime", "pena", "policia", "seguranca publica", "prisao", "violencia", "trafico", "processo penal"]),
        ("Economia e Tributação", ["tribut", "imposto", "irpf", "icms", "isen", "orcamento", "fiscal", "credito", "banco", "juros", "pix", "inflac", "microempresa"]),
        ("Trabalho e Previdência", ["trabalho", "clt", "salario", "previdenc", "inss", "aposentad", "trabalhador", "emprego", "fgts", "sindicat"]),
        ("Meio Ambiente e Clima", ["ambient", "florest", "clim", "desmat", "carbono", "agua", "residuo", "sustent", "bioma", "fauna", "energia renov"]),
        ("Direitos Humanos e Sociais", ["mulher", "crianca", "adolescent", "idoso", "deficienc", "pcd", "consumidor", "direito", "racismo", "familia", "assistencia social"]),
        ("Tecnologia e Inovação", ["inteligencia artificial", "dados pessoais", "internet", "digital", "redes sociais", "cibernet", "tecnolog", "telecom", "software"]),
        ("Agricultura e Pecuária", ["agro", "rural", "agricult", "pecuar", "produtor", "safra", "terra", "pesca"]),
        ("Transporte e Infraestrutura", ["transporte", "transito", "rodovia", "ferrovia", "aviac", "aereo", "mobilidade", "saneamento", "habitac"]),
        ("Cultura e Esporte", ["cultura", "esporte", "turismo", "patrimonio", "artista", "cinema", "musica"]),
    ]
    for tema, kws in rules:
        if any(kw in e for kw in kws):
            return tema
    return "Administração Pública"


def is_simbolico(ementa: str, temas: list[str] | None = None) -> bool:
    if temas:
        for t in temas:
            nt = normalize_text(t)
            if "homenag" in nt or "datas comemorativas" in nt:
                return True
    return bool(SIMBOLICO_RE.search(ementa or ""))


def download_file(name: str, url: str, dest: Path, accept: str = "*/*", use_cache: bool = False) -> Path:
    if use_cache and dest.exists() and dest.stat().st_size > 100:
        print(f"  [CACHE] {name} ({dest.stat().st_size / 1_048_576:.2f} MB)")
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
    tmp = dest.with_suffix(dest.suffix + ".tmp")
    with urllib.request.urlopen(req, timeout=120) as resp:
        with open(tmp, "wb") as f:
            while True:
                chunk = resp.read(262144)
                if not chunk:
                    break
                f.write(chunk)
    tmp.replace(dest)
    print(f"  [OK]    {name} ({dest.stat().st_size / 1_048_576:.2f} MB)")
    return dest


def open_csv_text(path: Path) -> io.StringIO:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            return io.StringIO(raw.decode(enc))
        except UnicodeDecodeError:
            continue
    return io.StringIO(raw.decode("latin-1", errors="replace"))


def load_camara(ano: int, files: dict[str, Path]) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]], list[dict[str, Any]]]:
    """Retorna (parlamentares_base, despesas_por_id, todas_despesas_camara)."""
    print("\n[1/4] Processando Câmara dos Deputados...")

    deps_atuais = json.loads(files["camara_deps_atuais"].read_text(encoding="utf-8")).get("dados", [])
    deps_leg57 = json.loads(files["camara_deps_leg57"].read_text(encoding="utf-8")).get("dados", [])

    titulares_ids = {str(d["id"]) for d in deps_atuais}
    dep_map: dict[str, dict[str, Any]] = {}

    for d in deps_leg57 + deps_atuais:
        did = str(d["id"])
        dep_map[did] = {
            "id": did,
            "key": f"camara-{did}",
            "nome": clean_str(d.get("nome")),
            "casa": "Câmara dos Deputados",
            "partido": clean_str(d.get("siglaPartido")) or "S/P",
            "uf": clean_str(d.get("siglaUf")),
            "is_titular": did in titulares_ids,
            "condicao": "Titular" if did in titulares_ids else "Suplente / Afastado",
            "foto": f"https://www.camara.leg.br/internet/deputado/bandep/{did}.jpg",
        }

    # --- Assessores (Secretários Parlamentares) ---
    # Mapa de nome normalizado -> id do deputado para casar lotacao ("DEP. FULANO" ou "GABINETE ...")
    nome_to_dep_id: dict[str, str] = {}
    for did, d in dep_map.items():
        nn = normalize_text(d["nome"])
        if nn:
            nome_to_dep_id[nn] = did

    assessores_by_dep: dict[str, list[dict[str, Any]]] = defaultdict(list)
    with open_csv_text(files["camara_func_csv"]) as f:
        reader = csv.DictReader(f, delimiter=";")
        for row in reader:
            grupo = clean_str(row.get("grupo"))
            cod_grupo = clean_str(row.get("codGrupo"))
            cargo = clean_str(row.get("cargo"))
            # Secretários Parlamentares (codGrupo == 2 ou menção em grupo/cargo)
            if cod_grupo != "2" and "secretario parlamentar" not in normalize_text(grupo + " " + cargo):
                continue
            lotacao = clean_str(row.get("lotacao"))
            lot_norm = normalize_text(lotacao)
            # Limpa prefixos comuns: "dep ", "deputado ", "gabinete dep ", "gab "
            lot_clean = re.sub(r"^(gabinete\s+do\s+deputado|gabinete\s+da\s+deputada|gabinete\s+dep|gab\s+dep|deputado|deputada|dep)\s+", "", lot_norm).strip()
            did = nome_to_dep_id.get(lot_clean)
            if not did:
                # Fallback por substring se lotação tiver sufixo (ex: "fulano de tal - sp")
                lot_head = re.split(r"\s*[-/]\s*", lotacao)[-1] if " - " in lotacao else lotacao
                did = nome_to_dep_id.get(normalize_text(re.sub(r"^(DEP\.?|DEPUTAD[OA])\s+", "", lot_head, flags=re.IGNORECASE)))
            if did:
                assessores_by_dep[did].append({
                    "nome": clean_str(row.get("nome")).title(),
                    "cargo": cargo or "Secretário Parlamentar",
                    "data_nomeacao": clean_str(row.get("dataNomeacao") or row.get("dataInicioHistorico")),
                })

    # --- CEAP (Ano-YYYY.csv.zip) ---
    despesas_by_dep: dict[str, list[dict[str, Any]]] = defaultdict(list)
    all_despesas: list[dict[str, Any]] = []
    with zipfile.ZipFile(files["camara_ceap_zip"], "r") as zf:
        csv_names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
        if not csv_names:
            raise RuntimeError("Nenhum CSV encontrado no ZIP da CEAP da Câmara.")
        raw_bytes = zf.read(csv_names[0])
        text = raw_bytes.decode("utf-8-sig", errors="replace")
        reader = csv.DictReader(io.StringIO(text), delimiter=";")
        for row in reader:
            did = clean_str(row.get("ideCadastro") or row.get("nuDeputadoId"))
            if not did:
                continue
            # Ignorar registros institucionais de lideranças sem deputado individual
            nome_parl = clean_str(row.get("txNomeParlamentar"))
            uf = clean_str(row.get("sgUF"))
            if uf not in UFS_VALIDAS:
                continue
            vlr_doc = parse_brl_float(row.get("vlrDocumento"))
            vlr_liq = parse_brl_float(row.get("vlrLiquido"))
            # Em 2026, a exportação oficial da Câmara (CSV e API v2) grava vlrLiquido com sinal negativo
            # para despesas não-SIGEPA quando vlrDocumento > 0 (ex: doc=334.71, glosa=14.73, liq=-319.98).
            # Já estornos/créditos de passagens SIGEPA vêm com vlrDocumento < 0 e vlrLiquido < 0:
            # esses estornos devem ser abatidos do total líquido do deputado e da rubrica (não ignorados!).
            if vlr_doc < 0:
                estorno = -abs(vlr_liq if vlr_liq != 0 else vlr_doc)
                if estorno < 0:
                    despesas_by_dep[did].append({
                        "parl_id": did,
                        "casa": "Câmara dos Deputados",
                        "rubrica": clean_str(row.get("txtDescricao")) or "PASSAGEM AÉREA - SIGEPA",
                        "fornecedor": clean_str(row.get("txtFornecedor")) or "Estorno/Crédito",
                        "cnpj": clean_str(row.get("txtCNPJCPF")),
                        "valor": round(estorno, 2),
                        "data": clean_str(row.get("datEmissao"))[:10],
                        "url": "",
                        "is_estorno": True,
                    })
                continue
            if vlr_doc == 0:
                continue
            valor = abs(vlr_liq) if vlr_liq != 0 else max(0.0, vlr_doc - parse_brl_float(row.get("vlrGlosa")))
            if valor <= 0:
                continue
            rubrica = clean_str(row.get("txtDescricao")) or "OUTRAS DESPESAS"
            fornecedor = clean_str(row.get("txtFornecedor")) or "Fornecedor não informado"
            cnpj = clean_str(row.get("txtCNPJCPF"))
            data_doc = clean_str(row.get("datEmissao"))[:10]
            url_doc = clean_str(row.get("urlDocumento"))
            partido_row = clean_str(row.get("sgPartido"))

            if did not in dep_map:
                dep_map[did] = {
                    "id": did,
                    "key": f"camara-{did}",
                    "nome": nome_parl,
                    "casa": "Câmara dos Deputados",
                    "partido": partido_row or "S/P",
                    "uf": uf,
                    "is_titular": did in titulares_ids,
                    "condicao": "Titular" if did in titulares_ids else "Suplente / Afastado",
                    "foto": f"https://www.camara.leg.br/internet/deputado/bandep/{did}.jpg",
                }
            elif dep_map[did]["partido"] in ("", "S/P") and partido_row:
                dep_map[did]["partido"] = partido_row

            rec = {
                "parl_id": did,
                "casa": "Câmara dos Deputados",
                "rubrica": rubrica,
                "fornecedor": fornecedor,
                "cnpj": cnpj,
                "valor": round(valor, 2),
                "data": data_doc,
                "url": url_doc,
            }
            despesas_by_dep[did].append(rec)
            all_despesas.append(rec)

    # --- Proposições 2026 (PL, PEC, PLP) ---
    proposicoes_info: dict[str, dict[str, Any]] = {}
    with open_csv_text(files["camara_prop_csv"]) as f:
        reader = csv.DictReader(f, delimiter=";")
        for row in reader:
            sigla = clean_str(row.get("siglaTipo"))
            if sigla not in ("PL", "PEC", "PLP"):
                continue
            pid = clean_str(row.get("id"))
            if not pid:
                continue
            proposicoes_info[pid] = {
                "id": pid,
                "codigo": f"{sigla} {clean_str(row.get('numero'))}/{clean_str(row.get('ano'))}",
                "sigla": sigla,
                "ementa": clean_str(row.get("ementa")),
                "situacao": clean_str(row.get("ultimoStatus_descricaoSituacao")) or clean_str(row.get("ultimoStatus_descricaoTramitacao")) or "Em tramitação",
                "url": f"https://www.camara.leg.br/proposicoesWeb/fichadetramitacao?idProposicao={pid}",
                "temas": [],
            }

    # Temas oficiais
    with open_csv_text(files["camara_tem_csv"]) as f:
        reader = csv.DictReader(f, delimiter=";")
        for row in reader:
            uri = clean_str(row.get("uriProposicao"))
            pid = uri.rsplit("/", 1)[-1] if "/" in uri else ""
            if pid in proposicoes_info:
                tema = clean_str(row.get("tema"))
                if tema and tema not in proposicoes_info[pid]["temas"]:
                    proposicoes_info[pid]["temas"].append(tema)

    # Autores principais (ordemAssinatura == 1 ou proponente == 1)
    propostas_by_dep: dict[str, list[dict[str, Any]]] = defaultdict(list)
    seen_dep_prop: set[tuple[str, str]] = set()
    with open_csv_text(files["camara_aut_csv"]) as f:
        reader = csv.DictReader(f, delimiter=";")
        for row in reader:
            pid = clean_str(row.get("idProposicao"))
            if pid not in proposicoes_info:
                continue
            did = clean_str(row.get("idDeputadoAutor"))
            if not did:
                continue
            ordem = clean_str(row.get("ordemAssinatura"))
            proponente = clean_str(row.get("proponente"))
            if ordem != "1" and proponente != "1":
                continue
            if (did, pid) in seen_dep_prop:
                continue
            seen_dep_prop.add((did, pid))
            propostas_by_dep[did].append(proposicoes_info[pid])

    # Anexa assessores e propostas ao dep_map (mantém apenas deputados que tiveram despesas ou são titulares)
    parls: list[dict[str, Any]] = []
    for did, d in dep_map.items():
        if not despesas_by_dep.get(did) and not d["is_titular"]:
            continue
        d["assessores_raw"] = assessores_by_dep.get(did, [])
        d["propostas_raw"] = propostas_by_dep.get(did, [])
        parls.append(d)

    print(f"  Câmara: {len(parls)} deputados ({sum(1 for p in parls if p['is_titular'])} titulares), "
          f"{len(all_despesas)} notas CEAP, {sum(len(v) for v in assessores_by_dep.values())} secretários mapeados, "
          f"{len(proposicoes_info)} PL/PEC/PLP em {ano}.")
    return parls, despesas_by_dep, all_despesas


def _extract_senadores_list(payload: dict[str, Any]) -> list[dict[str, Any]]:
    for root_key in ("ListaParlamentarEmExercicio", "ListaParlamentarLegislatura"):
        root = payload.get(root_key)
        if root:
            parls = root.get("Parlamentares", {}).get("Parlamentar", [])
            if isinstance(parls, dict):
                return [parls]
            return parls or []
    return []


def load_senado(ano: int, files: dict[str, Path]) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]], list[dict[str, Any]]]:
    """Retorna (parlamentares_base, despesas_por_id, todas_despesas_senado)."""
    print("\n[2/4] Processando Senado Federal...")

    atuais_raw = _extract_senadores_list(json.loads(files["senado_atuais"].read_text(encoding="utf-8")))
    leg57_raw = _extract_senadores_list(json.loads(files["senado_leg57"].read_text(encoding="utf-8")))

    titulares_ids: set[str] = set()
    sen_map: dict[str, dict[str, Any]] = {}

    for lista, is_atual in ((leg57_raw, False), (atuais_raw, True)):
        for item in lista:
            ident = item.get("IdentificacaoParlamentar", {})
            sid = clean_str(ident.get("CodigoParlamentar"))
            if not sid:
                continue
            if is_atual:
                titulares_ids.add(sid)
            partido = clean_str(ident.get("SiglaPartidoParlamentar"))
            uf = clean_str(ident.get("UfParlamentar"))
            # Fallback para mandato caso atual não traga UF
            if not uf:
                mand = item.get("Mandato") or (item.get("Mandatos", {}).get("Mandato") if isinstance(item.get("Mandatos"), dict) else None)
                if isinstance(mand, list) and mand:
                    mand = mand[0]
                if isinstance(mand, dict):
                    uf = clean_str(mand.get("UfParlamentar"))
            foto = clean_str(ident.get("UrlFotoParlamentar")).replace("http://", "https://")
            if not foto:
                foto = f"https://www.senado.leg.br/senadores/img/fotos-oficiais/senador{sid}.jpg"

            prev = sen_map.get(sid)
            sen_map[sid] = {
                "id": sid,
                "key": f"senado-{sid}",
                "nome": clean_str(ident.get("NomeParlamentar")) or (prev["nome"] if prev else ""),
                "nome_completo": clean_str(ident.get("NomeCompletoParlamentar")) or (prev.get("nome_completo", "") if prev else ""),
                "casa": "Senado Federal",
                "partido": partido or (prev["partido"] if prev and prev["partido"] not in ("", "S/P") else "S/P"),
                "uf": uf or (prev["uf"] if prev else ""),
                "is_titular": sid in titulares_ids,
                "condicao": "Titular" if sid in titulares_ids else "Suplente / Afastado",
                "foto": foto,
            }

    # Índice por nome normalizado para casar servidores e matérias
    nome_to_sen_id: dict[str, str] = {}
    for sid, s in sen_map.items():
        for cand in (s["nome"], s.get("nome_completo", "")):
            nc = normalize_text(cand)
            if nc:
                nome_to_sen_id[nc] = sid

    def match_senador_by_text(txt: str) -> str | None:
        nt = normalize_text(txt)
        if not nt:
            return None
        # Remove prefixos "gabinete do senador", "gabinete da senadora", "senador", "senadora"
        cleaned = re.sub(r"^(gabinete\s+d[oa]\s+senador[a]?|gab\.?\s+sen\.?|senador[a]?)\s+", "", nt).strip()
        if cleaned in nome_to_sen_id:
            return nome_to_sen_id[cleaned]
        # Match por contenção exata de nome parlamentar (do mais longo para o mais curto para evitar colisão)
        for nm, sid in sorted(nome_to_sen_id.items(), key=lambda x: len(x[0]), reverse=True):
            if len(nm) >= 6 and (nm in cleaned or cleaned in nm):
                return sid
        return None

    # --- Servidores Comissionados (Assessores de Gabinete) ---
    assessores_by_sen: dict[str, list[dict[str, Any]]] = defaultdict(list)
    if files.get("senado_serv") and files["senado_serv"].exists():
        serv_data = json.loads(files["senado_serv"].read_text(encoding="utf-8"))
        for sv in serv_data:
            if clean_str(sv.get("situacao")).upper() != "ATIVO":
                continue
            lot = sv.get("lotacao") or {}
            lot_nome = clean_str(lot.get("nome"))
            if "gabinete" not in normalize_text(lot_nome) and "senador" not in normalize_text(lot_nome):
                continue
            sid = match_senador_by_text(lot_nome)
            if sid:
                cargo_obj = sv.get("cargo") or {}
                func_obj = sv.get("funcao") or {}
                cargo_nome = clean_str(
                    (func_obj.get("nome") if isinstance(func_obj, dict) else func_obj)
                    or (cargo_obj.get("nome") if isinstance(cargo_obj, dict) else cargo_obj)
                    or sv.get("vinculo")
                    or "Assessor Parlamentar"
                )
                assessores_by_sen[sid].append({
                    "nome": clean_str(sv.get("nome")).title(),
                    "cargo": cargo_nome,
                    "data_nomeacao": str(sv.get("ano_admissao") or ""),
                })

    # --- CEAPS 2026 (ADM JSON oficial) ---
    despesas_by_sen: dict[str, list[dict[str, Any]]] = defaultdict(list)
    all_despesas: list[dict[str, Any]] = []
    ceaps_raw = json.loads(files["senado_ceaps"].read_text(encoding="utf-8"))
    for row in ceaps_raw:
        sid = clean_str(row.get("codSenador"))
        nome_sen = clean_str(row.get("nomeSenador")).title()
        if not sid:
            sid = match_senador_by_text(nome_sen) or ""
        if not sid:
            continue
        valor = parse_brl_float(row.get("valorReembolsado"))
        if valor <= 0:
            continue
        rubrica = clean_str(row.get("tipoDespesa")) or "OUTRAS DESPESAS CEAPS"
        fornecedor = clean_str(row.get("fornecedor")) or "Fornecedor não informado"
        cnpj = clean_str(row.get("cpfCnpj"))
        data_doc = clean_str(row.get("data"))[:10]
        url_doc = f"https://www6g.senado.leg.br/transparencia/sen/{sid}/?ano={ano}#conteudo_transparencia"

        if sid not in sen_map:
            sen_map[sid] = {
                "id": sid,
                "key": f"senado-{sid}",
                "nome": nome_sen,
                "casa": "Senado Federal",
                "partido": "S/P",
                "uf": "DF",
                "is_titular": sid in titulares_ids,
                "condicao": "Titular" if sid in titulares_ids else "Suplente / Afastado",
                "foto": f"https://www.senado.leg.br/senadores/img/fotos-oficiais/senador{sid}.jpg",
            }

        rec = {
            "parl_id": sid,
            "casa": "Senado Federal",
            "rubrica": rubrica,
            "fornecedor": fornecedor,
            "cnpj": cnpj,
            "valor": round(valor, 2),
            "data": data_doc,
            "url": url_doc,
        }
        despesas_by_sen[sid].append(rec)
        all_despesas.append(rec)

    # --- Proposições 2026 (PL, PEC, PLP) ---
    propostas_by_sen: dict[str, list[dict[str, Any]]] = defaultdict(list)
    seen_sen_prop: set[tuple[str, str]] = set()
    total_mat = 0
    for key in ("senado_pl", "senado_pec", "senado_plp"):
        fpath = files.get(key)
        if not fpath or not fpath.exists():
            continue
        try:
            items = json.loads(fpath.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(items, list):
            continue
        for m in items:
            autoria = clean_str(m.get("autoria"))
            if not autoria or not re.match(r"^Senador[a]?\s+", autoria, flags=re.IGNORECASE):
                continue
            # Primeiro autor se houver múltiplos separados por vírgula / "e outros"
            first_author = re.split(r"\s*,\s*|\s+e\s+outros", autoria, maxsplit=1)[0]
            sid = match_senador_by_text(first_author)
            if not sid:
                continue
            cod_mat = clean_str(m.get("codigoMateria") or m.get("id"))
            ident = clean_str(m.get("identificacao"))
            if not ident or (sid, ident) in seen_sen_prop:
                continue
            seen_sen_prop.add((sid, ident))
            ementa = clean_str(m.get("ementa"))
            tema = infer_tema_from_ementa(ementa)
            total_mat += 1
            propostas_by_sen[sid].append({
                "id": cod_mat,
                "codigo": ident,
                "sigla": ident.split(" ")[0] if " " in ident else "PL",
                "ementa": ementa,
                "situacao": clean_str(m.get("situacaoAtual")) or "Em tramitação",
                "url": f"https://www25.senado.leg.br/web/atividade/materias/-/materia/{cod_mat}" if cod_mat else clean_str(m.get("urlDocumento")),
                "temas": [tema],
            })

    parls: list[dict[str, Any]] = []
    for sid, s in sen_map.items():
        if not despesas_by_sen.get(sid) and not s["is_titular"]:
            continue
        s.pop("nome_completo", None)
        s["assessores_raw"] = assessores_by_sen.get(sid, [])
        s["propostas_raw"] = propostas_by_sen.get(sid, [])
        parls.append(s)

    print(f"  Senado: {len(parls)} senadores ({sum(1 for p in parls if p['is_titular'])} titulares), "
          f"{len(all_despesas)} notas CEAPS, {sum(len(v) for v in assessores_by_sen.values())} assessores mapeados, "
          f"{total_mat} PL/PEC/PLP de autoria senatorial em {ano}.")
    return parls, despesas_by_sen, all_despesas


def compute_rubric_stats(all_despesas: list[dict[str, Any]]) -> dict[tuple[str, str], dict[str, float]]:
    """Calcula mediana, média e desvio-padrão por (Casa, Rubrica) de forma 100% determinística."""
    buckets: dict[tuple[str, str], list[float]] = defaultdict(list)
    for d in all_despesas:
        buckets[(d["casa"], d["rubrica"])].append(d["valor"])

    stats: dict[tuple[str, str], dict[str, float]] = {}
    for key, vals in buckets.items():
        if len(vals) < 10:
            med = statistics.median(vals) if vals else 0.0
            stats[key] = {"n": len(vals), "mediana": round(med, 2), "media": round(statistics.mean(vals), 2), "std": 0.0}
        else:
            med = statistics.median(vals)
            mean = statistics.mean(vals)
            std = statistics.stdev(vals)
            stats[key] = {
                "n": len(vals),
                "mediana": round(med, 2),
                "media": round(mean, 2),
                "std": round(std, 2),
            }
    return stats


def build_outputs(
    ano: int,
    all_parls: list[dict[str, Any]],
    despesas_by_key: dict[str, list[dict[str, Any]]],
    stats_map: dict[tuple[str, str], dict[str, float]],
) -> dict[str, Any]:
    print("\n[3/4] Executando auditoria estatística e compilando JSONs otimizados...")

    PARL_DIR.mkdir(parents=True, exist_ok=True)
    # Limpa arquivos antigos de parlamentares antes de regravar
    for old_file in PARL_DIR.glob("*.json"):
        old_file.unlink()

    summary_parls: list[dict[str, Any]] = []
    detail_payloads: dict[str, dict[str, Any]] = {}
    total_notas_global = 0
    total_gasto_global = 0.0
    total_z3_global = 0
    total_atip_global = 0
    max_data_doc = ""

    today_iso = datetime.now(BRT).strftime("%Y-%m-%d")
    for p in all_parls:
        key = p["key"]
        casa = p["casa"]
        desps = despesas_by_key.get(key, [])

        total = max(0.0, round(sum(d["valor"] for d in desps), 2))
        desps_pos = [d for d in desps if not d.get("is_estorno") and d["valor"] > 0]
        qtd_notas = len(desps_pos)
        total_notas_global += qtd_notas
        total_gasto_global += total

        rubrica_totals: dict[str, float] = defaultdict(float)
        for d in desps:
            rubrica_totals[d["rubrica"]] += d["valor"]

        forn_map: dict[str, dict[str, Any]] = {}
        notas_atipicas: list[dict[str, Any]] = []
        maior_nota_val = 0.0
        maior_nota_rec: dict[str, Any] | None = None
        outliers_z3 = 0
        outliers_mediana = 0

        for d in desps_pos:
            val = d["valor"]
            rub = d["rubrica"]
            if d["data"] and d["data"] > max_data_doc and d["data"].startswith(str(ano)) and d["data"] <= today_iso:
                max_data_doc = d["data"]

            # Agrupa fornecedor (por CNPJ quando disponível, senão nome normalizado)
            fkey = d["cnpj"] or normalize_text(d["fornecedor"]) or "nao-informado"
            if fkey not in forn_map:
                forn_map[fkey] = {
                    "nome": d["fornecedor"],
                    "cnpj": d["cnpj"] or "Não informado",
                    "rubrica": rub,
                    "total": 0.0,
                    "notas": 0,
                }
            forn_map[fkey]["total"] += val
            forn_map[fkey]["notas"] += 1

            st = stats_map.get((casa, rub), {"mediana": 0.0, "media": 0.0, "std": 0.0, "n": 0})
            med = st["mediana"]
            std = st["std"]
            media = st["media"]
            multiplo = round(val / med, 1) if med > 0 else 1.0
            z_score = round((val - media) / std, 2) if std > 0 else 0.0

            is_z3 = st["n"] >= 10 and z_score >= 3.0
            is_med = st["n"] >= 10 and multiplo >= 5.0 and val >= 2000.0

            if is_z3:
                outliers_z3 += 1
            elif is_med:
                outliers_mediana += 1

            if is_z3 or is_med:
                criterio = "Z_SCORE" if is_z3 else "MULTIPLO_MEDIANA"
                notas_atipicas.append({
                    "rubrica": rub,
                    "regra_id": map_regra_id(casa, rub),
                    "fornecedor": d["fornecedor"],
                    "cnpj": d["cnpj"] or "Não informado",
                    "valor": val,
                    "data": d["data"],
                    "url": d["url"],
                    "z_score": z_score,
                    "multiplo": multiplo,
                    "mediana": med,
                    "criterio": criterio,
                })

            if val > maior_nota_val:
                maior_nota_val = val
                maior_nota_rec = {
                    "rubrica": rub,
                    "regra_id": map_regra_id(casa, rub),
                    "fornecedor": d["fornecedor"],
                    "cnpj": d["cnpj"] or "Não informado",
                    "valor": val,
                    "data": d["data"],
                    "url": d["url"],
                    "z_score": z_score,
                    "multiplo": multiplo,
                    "mediana": med,
                    "criterio": "Z_SCORE" if is_z3 else ("MULTIPLO_MEDIANA" if is_med else "MAIOR_NOTA"),
                }

        outliers_total = outliers_z3 + outliers_mediana
        total_z3_global += outliers_z3
        total_atip_global += outliers_total

        # Ordena fornecedores e notas atípicas
        top_forn_full = sorted(forn_map.values(), key=lambda x: x["total"], reverse=True)
        for tf in top_forn_full:
            tf["total"] = round(tf["total"], 2)
            tf["share"] = round((tf["total"] / total) * 100, 1) if total > 0 else 0.0

        notas_atipicas.sort(key=lambda x: (1 if x["criterio"] == "Z_SCORE" else 0, x["valor"]), reverse=True)

        # --- Proposições ---
        props_raw = p.get("propostas_raw", [])
        tema_counter: Counter[str] = Counter()
        estruturantes = 0
        simbolicos = 0
        projetos_fmt: list[dict[str, Any]] = []
        for pr in props_raw:
            temas = pr.get("temas") or [infer_tema_from_ementa(pr.get("ementa", ""))]
            simb = is_simbolico(pr.get("ementa", ""), temas)
            cat = "SIMBÓLICO" if simb else "ESTRUTURANTE"
            if simb:
                simbolicos += 1
            else:
                estruturantes += 1
            for t in temas:
                tema_counter[t] += 1
            projetos_fmt.append({
                "codigo": pr["codigo"],
                "ementa": pr["ementa"][:360],
                "categoria": cat,
                "situacao": pr["situacao"],
                "url": pr["url"],
            })

        # Ordena projetos: estruturantes primeiro
        projetos_fmt.sort(key=lambda x: (0 if x["categoria"] == "ESTRUTURANTE" else 1, x["codigo"]))
        qtd_pl = len(props_raw)
        pct_estrut = round((estruturantes / qtd_pl) * 100, 1) if qtd_pl > 0 else 0.0
        top_temas = [{"tema": t, "qtd": q} for t, q in tema_counter.most_common(5)]

        # --- Assessores e estimativa transparente ---
        assessores_list = sorted(p.get("assessores_raw", []), key=lambda x: x["nome"])
        qtd_assessores = len(assessores_list)
        est_mensal = EST_SALARIO_MENSAL_CAMARA if casa == "Câmara dos Deputados" else EST_SALARIO_MENSAL_SENADO
        custo_equipe_est = round(qtd_assessores * est_mensal * 13.0, 2) if qtd_assessores > 0 else 0.0
        salario_ref = SUBSIDIO_ANUAL_REF if p["is_titular"] else 0.0
        # Zero auxílio-moradia presumido: apenas dados oficiais + estimativas claramente rotuladas
        custo_total_est = round(total + custo_equipe_est + salario_ref, 2)

        rubricas_clean = {k: round(v, 2) for k, v in sorted(rubrica_totals.items(), key=lambda kv: kv[1], reverse=True) if v > 0}

        summary_item = {
            "key": key,
            "id": p["id"],
            "nome": p["nome"],
            "casa": casa,
            "partido": p["partido"],
            "uf": p["uf"],
            "is_titular": p["is_titular"],
            "condicao": p["condicao"],
            "foto": p["foto"],
            "total": total,
            "salario_ref_anual": salario_ref,
            "custo_equipe_est": custo_equipe_est,
            "custo_total_est": custo_total_est,
            "qtd_assessores": qtd_assessores,
            "notas": qtd_notas,
            "fornecedores_distintos": len(forn_map),
            "maior_nota": round(maior_nota_val, 2),
            "maior_nota_obj": maior_nota_rec,
            "outliers_z3": outliers_z3,
            "outliers_total": outliers_total,
            "ticket_medio": round(total / qtd_notas, 2) if qtd_notas > 0 else 0.0,
            "rubricas": rubricas_clean,
            "top_fornecedores": top_forn_full[:3],
            "propostas": {
                "qtd_projetos_lei": qtd_pl,
                "qtd_estruturantes": estruturantes,
                "qtd_simbolicos": simbolicos,
                "pct_estruturante": pct_estrut,
                "top_temas": top_temas[:3],
                "top_projeto": projetos_fmt[0] if projetos_fmt else None,
            },
        }
        summary_parls.append(summary_item)

        detail_payloads[key] = {
            "key": key,
            "assessores": assessores_list,
            "top_fornecedores": top_forn_full[:10],
            "notas_atipicas": notas_atipicas[:30],
            "rubricas": rubricas_clean,
            "propostas": {
                "qtd_projetos_lei": qtd_pl,
                "qtd_estruturantes": estruturantes,
                "qtd_simbolicos": simbolicos,
                "pct_estruturante": pct_estrut,
                "top_temas": top_temas,
                "top_projetos": projetos_fmt[:12],
            },
        }

    # Posição nacional por CEAP
    summary_parls.sort(key=lambda x: x["total"], reverse=True)
    for idx, item in enumerate(summary_parls, start=1):
        item["posicao_nacional"] = idx

    # Grava arquivos individuais (minificados)
    for key, payload in detail_payloads.items():
        (PARL_DIR / f"{key}.json").write_text(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )

    now_brt = datetime.now(BRT)
    ufs_presentes = sorted({p["uf"] for p in summary_parls if p["uf"] in UFS_VALIDAS})
    cam_list = [p for p in summary_parls if p["casa"] == "Câmara dos Deputados"]
    sen_list = [p for p in summary_parls if p["casa"] == "Senado Federal"]

    summary_doc = {
        "meta": {
            "ano": ano,
            "gerado_em": now_brt.strftime("%Y-%m-%d %H:%M BRT"),
            "gerado_em_br": now_brt.strftime("%d/%m/%Y às %H:%M"),
            "ultima_nota_data": max_data_doc,
            "total_parlamentares": len(summary_parls),
            "total_titulares": sum(1 for p in summary_parls if p["is_titular"]),
            "total_camara": len(cam_list),
            "total_camara_titulares": sum(1 for p in cam_list if p["is_titular"]),
            "total_senado": len(sen_list),
            "total_senado_titulares": sum(1 for p in sen_list if p["is_titular"]),
            "total_notas": total_notas_global,
            "total_gasto_ceap": round(total_gasto_global, 2),
            "total_outliers_z3": total_z3_global,
            "total_outliers_total": total_atip_global,
            "criterio_atipica": "Z-Score ≥ 3.0 na rubrica/Casa OU valor ≥ 5x a mediana (mín. R$ 2.000)",
            "aviso_consolidacao": f"Exercício {ano} • Parlamentares têm até 90 dias para protocolar notas de fim de ano (consolidação oficial até mar/{ano + 1}).",
        },
        "ufs": ufs_presentes,
        "regras": REGRAS_LEGAIS,
        "parlamentares": summary_parls,
    }

    summary_path = DATA_DIR / "summary.json"
    summary_text = json.dumps(summary_doc, ensure_ascii=False, separators=(",", ":"))
    summary_path.write_text(summary_text, encoding="utf-8")

    print("\n[4/4] Resumo do Build:")
    print(f"  summary.json : {summary_path.stat().st_size / 1024:.1f} KB")
    print(f"  parl/*.json  : {len(detail_payloads)} arquivos (média {sum(f.stat().st_size for f in PARL_DIR.glob('*.json')) / max(1, len(detail_payloads)) / 1024:.1f} KB/parl)")
    print(f"  Parlamentares: {summary_doc['meta']['total_parlamentares']} ({summary_doc['meta']['total_titulares']} titulares)")
    print(f"  Notas CEAP/S : {total_notas_global:,} | Total: R$ {total_gasto_global:,.2f}")
    print(f"  Outliers     : {total_z3_global:,} (Z>=3) | {total_atip_global:,} (total sinalizadas)")
    print(f"  Última nota  : {max_data_doc}")
    return summary_doc["meta"]


def main() -> None:
    parser = argparse.ArgumentParser(description="Pipeline determinístico Legislativo Wrapped (Dados Abertos)")
    parser.add_argument("--ano", type=int, default=2026, help="Exercício legislativo (padrão: 2026)")
    parser.add_argument("--use-cache", action="store_true", help="Reaproveitar arquivos já baixados em data_raw/")
    args = parser.parse_args()

    ano = args.ano
    raw_ano = RAW_DIR / str(ano)
    raw_ano.mkdir(parents=True, exist_ok=True)

    print(f"=== LEGISLATIVO WRAPPED {ano} • PIPELINE DADOS ABERTOS ===")
    print(f"Baixando fontes oficiais da Câmara e do Senado (cache={'ON' if args.use_cache else 'OFF'})...")

    downloads = {
        "camara_ceap_zip": (f"https://www.camara.leg.br/cotas/Ano-{ano}.csv.zip", raw_ano / f"camara_ceap_{ano}.csv.zip", "*/*"),
        "camara_deps_atuais": ("https://dadosabertos.camara.leg.br/api/v2/deputados?itens=1000", raw_ano / "camara_deps_atuais.json", "application/json"),
        "camara_deps_leg57": ("https://dadosabertos.camara.leg.br/api/v2/deputados?idLegislatura=57&itens=1000", raw_ano / "camara_deps_leg57.json", "application/json"),
        "camara_func_csv": ("https://dadosabertos.camara.leg.br/arquivos/funcionarios/csv/funcionarios.csv", raw_ano / "camara_funcionarios.csv", "*/*"),
        "camara_prop_csv": (f"https://dadosabertos.camara.leg.br/arquivos/proposicoes/csv/proposicoes-{ano}.csv", raw_ano / f"camara_proposicoes_{ano}.csv", "*/*"),
        "camara_aut_csv": (f"https://dadosabertos.camara.leg.br/arquivos/proposicoesAutores/csv/proposicoesAutores-{ano}.csv", raw_ano / f"camara_autores_{ano}.csv", "*/*"),
        "camara_tem_csv": (f"https://dadosabertos.camara.leg.br/arquivos/proposicoesTemas/csv/proposicoesTemas-{ano}.csv", raw_ano / f"camara_temas_{ano}.csv", "*/*"),
        "senado_ceaps": (f"https://adm.senado.gov.br/adm-dadosabertos/api/v1/senadores/despesas_ceaps/{ano}", raw_ano / f"senado_ceaps_{ano}.json", "application/json"),
        "senado_atuais": ("https://legis.senado.leg.br/dadosabertos/senador/lista/atual.json", raw_ano / "senado_atuais.json", "application/json"),
        "senado_leg57": ("https://legis.senado.leg.br/dadosabertos/senador/lista/legislatura/57.json", raw_ano / "senado_leg57.json", "application/json"),
        "senado_serv": ("https://adm.senado.gov.br/adm-dadosabertos/api/v1/servidores/servidores", raw_ano / "senado_servidores.json", "application/json"),
        "senado_pl": (f"https://legis.senado.leg.br/dadosabertos/processo?ano={ano}&sigla=PL", raw_ano / f"senado_pl_{ano}.json", "application/json"),
        "senado_pec": (f"https://legis.senado.leg.br/dadosabertos/processo?ano={ano}&sigla=PEC", raw_ano / f"senado_pec_{ano}.json", "application/json"),
        "senado_plp": (f"https://legis.senado.leg.br/dadosabertos/processo?ano={ano}&sigla=PLP", raw_ano / f"senado_plp_{ano}.json", "application/json"),
    }

    files: dict[str, Path] = {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = {
            pool.submit(download_file, name, url, dest, acc, args.use_cache): name
            for name, (url, dest, acc) in downloads.items()
        }
        for fut in as_completed(futs):
            name = futs[fut]
            try:
                files[name] = fut.result()
            except Exception as exc:
                print(f"  [WARN] Falha ao baixar {name}: {exc}")
                if name in ("camara_ceap_zip", "senado_ceaps"):
                    raise

    cam_parls, cam_desps_by_id, cam_all_desps = load_camara(ano, files)
    sen_parls, sen_desps_by_id, sen_all_desps = load_senado(ano, files)

    all_parls = cam_parls + sen_parls
    all_desps = cam_all_desps + sen_all_desps
    despesas_by_key: dict[str, list[dict[str, Any]]] = {}
    for did, lst in cam_desps_by_id.items():
        despesas_by_key[f"camara-{did}"] = lst
    for sid, lst in sen_desps_by_id.items():
        despesas_by_key[f"senado-{sid}"] = lst

    stats_map = compute_rubric_stats(all_desps)
    build_outputs(ano, all_parls, despesas_by_key, stats_map)
    print("\nPipeline concluído com sucesso!")


if __name__ == "__main__":
    main()
