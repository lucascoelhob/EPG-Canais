import gzip
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

EPG_URL = os.environ.get(
    "EPG_URL",
    "https://vinnyoliveira.github.io/epg-br/epg-rich-24h.xml",
).strip()
PASTA_SAIDA = os.environ.get("PASTA_SAIDA", "canais").strip()
LIMPAR_EMOJIS = os.environ.get("LIMPAR_EMOJIS", "1") == "1"
IGNORAR_WEBP = os.environ.get("IGNORAR_WEBP", "1") == "1"
# "categoria" mantém [inicio, fim, titulo, categoria] no epg.json;
# "desc" grava um resumo curto (sem emojis) como 4º item no epg.json.
MODO_EXTRA = os.environ.get("MODO_EXTRA", "categoria").strip().lower()

# Caso queira forçar manualmente um ID específico para um nome normalizado:
# exemplo: "sbt rio": "SBTRio.br"
PREFERENCIA_ID: dict[str, str] = {}

HOSTS_INSTAVEIS = (
    "googleplusimages.com",
    "encrypted-tbn0.gstatic.com",
    "iptv-epg.org",
    "i.imgur.com",
)

MAPA_CATEGORIAS = {
    "ACTION": "Ação",
    "ADVENTURE": "Aventura",
    "ANIMATION": "Animação",
    "CHILDREN": "Infantil",
    "COMEDY": "Comédia",
    "COOKING": "Culinária",
    "CRIME": "Crime",
    "CULTURE": "Cultura",
    "DOCUMENTARY": "Documentário",
    "DRAMA": "Drama",
    "EDUCATION": "Educação",
    "ENTERTAINMENT": "Entretenimento",
    "FAMILY": "Família",
    "FILM": "Filme",
    "HISTORY": "História",
    "HORROR": "Terror",
    "KIDS": "Infantil",
    "LIFESTYLE": "Estilo de Vida",
    "LIFE_STYLE": "Estilo de Vida",
    "MOVIE": "Filme",
    "MOVIES": "Filme",
    "MUSIC": "Música",
    "MYSTERY": "Mistério",
    "NATURE": "Natureza",
    "NEWS": "Notícias",
    "REALITY": "Reality",
    "ROMANCE": "Romance",
    "SCIENCE": "Ciência",
    "SCIFI": "Ficção Científica",
    "SCI-FI": "Ficção Científica",
    "SERIES": "Série",
    "SHOW": "Programa",
    "SPORT": "Esporte",
    "SPORTS": "Esporte",
    "THRILLER": "Suspense",
    "TRAVEL": "Viagem",
    "VARIETY": "Variedades",
}

MAPA_RATING = {
    "GA": "L",
    "L": "L",
    "PG-10": "10",
    "PG-12": "12",
    "PG-14": "14",
    "PG-16": "16",
    "PG-18": "18",
    "10": "10",
    "12": "12",
    "14": "14",
    "16": "16",
    "18": "18",
}

CTRL_CHARS_RE = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F]")
EMOJI_RE = re.compile(
    "["
    "\U0001F1E0-\U0001F1FF"
    "\U0001F300-\U0001F5FF"
    "\U0001F600-\U0001F64F"
    "\U0001F680-\U0001F6FF"
    "\U0001F700-\U0001F77F"
    "\U0001F780-\U0001F7FF"
    "\U0001F800-\U0001F8FF"
    "\U0001F900-\U0001F9FF"
    "\U0001FA00-\U0001FA6F"
    "\U0001FA70-\U0001FAFF"
    "\u231A-\u231B"
    "\u23E9-\u23F3"
    "\u23F8-\u23FA"
    "\u25AA-\u25FE"
    "\u2600-\u26FF"
    "\u2700-\u27BF"
    "\u200D"
    "\uFE0F"
    "]+",
    flags=re.UNICODE,
)
ALIAS_CORROMPIDO_RE = re.compile(r"[A-Za-zÀ-ÿ]\?|\?[A-Za-zÀ-ÿ]")


def baixar_xml(url: str, tentativas: int = 3, timeout: int = 60) -> str:
    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; EPG-Canais-Bot/1.0)",
        "Accept": "application/xml,text/xml,*/*;q=0.8",
    }
    ultimo_erro = None
    for i in range(1, tentativas + 1):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                enc = (resp.headers.get("Content-Encoding") or "").lower()
                if "gzip" in enc or url.lower().endswith(".gz") or raw[:2] == b"\x1f\x8b":
                    raw = gzip.decompress(raw)
            texto = raw.decode("utf-8", errors="replace")
            return CTRL_CHARS_RE.sub("", texto)
        except (urllib.error.URLError, TimeoutError, OSError, gzip.BadGzipFile) as exc:
            ultimo_erro = exc
            print(f"[aviso] Tentativa {i}/{tentativas} falhou: {exc}")
            if i < tentativas:
                time.sleep(3 * i)
    raise RuntimeError(f"Não foi possível baixar {url}: {ultimo_erro}")


def limpar_texto(texto: str | None) -> str:
    if not texto:
        return ""
    if LIMPAR_EMOJIS:
        texto = EMOJI_RE.sub(" ", texto)
    texto = re.sub(r"[\r\n\t]+", " ", texto)
    return re.sub(r"\s{2,}", " ", texto).strip()


def normalizar_nome(nome: str) -> str:
    texto = limpar_texto(nome)
    nfkd = unicodedata.normalize("NFKD", texto)
    sem_acento = "".join(c for c in nfkd if not unicodedata.combining(c))
    sem_acento = sem_acento.lower().replace("+", " plus ")
    sem_acento = re.sub(r"[^a-z0-9\s]", " ", sem_acento)
    return re.sub(r"\s+", " ", sem_acento).strip()


def logo_segura(url: str) -> str:
    u = url.strip()
    if not u:
        return ""
    low = u.lower()
    if IGNORAR_WEBP and (low.endswith(".webp") or "format=webp" in low or ".webp?" in low):
        return ""
    if any(host in low for host in HOSTS_INSTAVEIS):
        return ""
    return u


def parse_xmltv_time(valor: str | None) -> int | None:
    if not valor:
        return None
    m = re.match(r"^(\d{14})(?:\s*([+-]\d{4}))?$", valor.strip())
    if not m:
        return None
    dt_str, tz_str = m.group(1), m.group(2)
    try:
        if tz_str:
            dt = datetime.strptime(f"{dt_str} {tz_str}", "%Y%m%d%H%M%S %z")
        else:
            dt = datetime.strptime(dt_str, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
        return int(dt.astimezone(timezone.utc).timestamp())
    except ValueError:
        return None


def parse_date_valida(prog_el: ET.Element) -> tuple[str, bool]:
    date_el = prog_el.find("date")
    if date_el is None or not date_el.text or not date_el.text.strip():
        return "", False
    m = re.match(r"^(\d{4})", date_el.text.strip())
    if not m:
        return "", True
    ano = int(m.group(1))
    ano_max = datetime.now(timezone.utc).year + 2
    if 1900 <= ano <= ano_max:
        return str(ano), False
    return "", True


def parse_episode_num(prog_el: ET.Element) -> str:
    onscreen = ""
    xmltv_ns = ""
    for ep in prog_el.findall("episode-num"):
        sys_attr = (ep.attrib.get("system") or "").strip().lower()
        val = (ep.text or "").strip()
        if not val:
            continue
        if sys_attr == "onscreen" and not onscreen:
            onscreen = limpar_texto(val)
        elif sys_attr == "xmltv_ns" and not xmltv_ns:
            partes = val.split(".")
            try:
                s = int(partes[0].split("/")[0].strip()) + 1 if len(partes) > 0 and partes[0].strip() else None
                e = int(partes[1].split("/")[0].strip()) + 1 if len(partes) > 1 and partes[1].strip() else None
            except ValueError:
                s, e = None, None
            if s is not None and e is not None and 1 <= s <= 100 and 1 <= e <= 5000:
                xmltv_ns = f"S{s:02d}E{e:02d}"
            elif e is not None and 1 <= e <= 5000:
                xmltv_ns = f"E{e:02d}"
    return onscreen or xmltv_ns


def parse_rating(prog_el: ET.Element) -> str:
    melhor = ""
    for r in prog_el.findall("rating"):
        val_el = r.find("value")
        if val_el is None or not val_el.text:
            continue
        raw = val_el.text.strip().upper()
        norm = MAPA_RATING.get(raw, raw)
        sys_attr = (r.attrib.get("system") or "").strip().lower()
        if sys_attr in ("age", "classificação indicativa", "classificacao indicativa"):
            return norm
        if not melhor:
            melhor = norm
    return melhor


def traduzir_categoria(prog_el: ET.Element) -> str:
    for cat_el in prog_el.findall("category"):
        raw = limpar_texto(cat_el.text)
        if not raw:
            continue
        chave = raw.upper().replace(" ", "_")
        if chave in MAPA_CATEGORIAS:
            return MAPA_CATEGORIAS[chave]
        return raw.replace("_", " ").title() if raw.isupper() else raw
    return ""


def extrair_aliases(ch_el: ET.Element) -> list[str]:
    limpos: list[str] = []
    com_ruido: list[str] = []
    for dn in ch_el.findall("display-name"):
        texto = limpar_texto(dn.text)
        if not texto:
            continue
        if ALIAS_CORROMPIDO_RE.search(texto):
            com_ruido.append(texto)
        else:
            limpos.append(texto)
    return limpos if limpos else com_ruido


def gravar_texto_atomico(caminho: str, conteudo: str) -> None:
    tmp = f"{caminho}.tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(conteudo)
    os.replace(tmp, caminho)


def remover_sobreposicoes(
    programas: list[tuple[int, int, str, str]]
) -> list[tuple[int, int, str, str]]:
    if not programas:
        return []
    programas.sort(key=lambda x: (x[0], x[1]))
    saida: list[tuple[int, int, str, str]] = []
    for ini, fim, tit, extra in programas:
        if fim <= ini:
            continue
        if saida:
            p_ini, p_fim, p_tit, p_extra = saida[-1]
            if p_ini == ini and p_fim == fim and p_tit == tit:
                continue
            if p_fim > ini:
                if ini > p_ini:
                    saida[-1] = (p_ini, ini, p_tit, p_extra)
                else:
                    # Mesmo início: mantém o item mais novo/mais longo
                    if fim >= p_fim:
                        saida[-1] = (ini, fim, tit, extra)
                    continue
        saida.append((ini, fim, tit, extra))
    return saida


def main() -> None:
    print(f"[info] Baixando EPG de: {EPG_URL}")
    xml_texto = baixar_xml(EPG_URL)

    try:
        root = ET.fromstring(xml_texto)
    except ET.ParseError as exc:
        print(f"[erro] XML inválido ou truncado: {exc}")
        sys.exit(1)

    agora = int(time.time())
    janela_comp_ini = agora - 6 * 3600
    janela_comp_fim = agora + 72 * 3600
    janela_leve_ini = agora - 3 * 3600
    janela_leve_fim = agora + 30 * 3600

    canais: dict[str, dict] = {}
    canais_sem_icon = 0
    logos_filtrados = 0

    for ch in root.findall("channel"):
        cid = (ch.attrib.get("id") or "").strip()
        if not cid:
            continue
        icon_el = ch.find("icon")
        if icon_el is None or not (icon_el.attrib.get("src") or "").strip():
            canais_sem_icon += 1
            logo = ""
        else:
            raw_logo = icon_el.attrib.get("src", "").strip()
            logo = logo_segura(raw_logo)
            if raw_logo and not logo:
                logos_filtrados += 1
        canais[cid] = {
            "aliases": extrair_aliases(ch),
            "logo": logo,
        }

    brutos: dict[str, list[tuple[int, int, str, str]]] = {}
    datas_invalidas = 0
    programas_estimados = 0

    for prog in root.findall("programme"):
        cid = (prog.attrib.get("channel") or "").strip()
        if not cid:
            continue
        ini = parse_xmltv_time(prog.attrib.get("start"))
        fim = parse_xmltv_time(prog.attrib.get("stop"))
        if ini is None or fim is None or fim <= ini:
            continue
        if fim <= janela_comp_ini or ini >= janela_comp_fim:
            continue

        title_el = prog.find("title")
        titulo = limpar_texto(title_el.text if title_el is not None else "")
        if not titulo:
            continue

        ano, ano_ruim = parse_date_valida(prog)
        if ano_ruim:
            datas_invalidas += 1

        desc_el = prog.find("desc")
        desc_raw = desc_el.text if desc_el is not None and desc_el.text else ""
        if "grade estimada com base no dia anterior" in desc_raw.lower():
            programas_estimados += 1

        cat = traduzir_categoria(prog)

        if MODO_EXTRA == "desc":
            partes_extra = []
            sub = limpar_texto(prog.findtext("sub-title"))
            ep = parse_episode_num(prog)
            rating = parse_rating(prog)
            desc = limpar_texto(desc_raw)
            if sub:
                partes_extra.append(sub)
            meta = " | ".join(x for x in (ep, ano, cat, f"[{rating}]" if rating else "") if x)
            if meta:
                partes_extra.append(meta)
            if desc and desc.lower() != "nspor":
                partes_extra.append(desc)
            extra = " — ".join(partes_extra)[:320]
        else:
            extra = cat

        brutos.setdefault(cid, []).append((ini, fim, titulo, extra))

    g_completo: dict[str, list[list]] = {}
    g_leve: dict[str, list[list]] = {}
    total_comp = 0
    total_leve = 0

    for cid, lista in sorted(brutos.items()):
        limpa = remover_sobreposicoes(lista)
        if not limpa:
            continue
        g_completo[cid] = [[ini, fim, tit, extra] for ini, fim, tit, extra in limpa]
        total_comp += len(g_completo[cid])

        leve_itens = [
            [ini, fim, tit]
            for ini, fim, tit, _ in limpa
            if fim > janela_leve_ini and ini < janela_leve_fim
        ]
        if leve_itens:
            g_leve[cid] = leve_itens
            total_leve += len(leve_itens)

    if not g_leve:
        print("[erro] Nenhum programa válido na janela do epg-leve.json. Mantendo arquivos antigos.")
        sys.exit(1)

    # Mapeamento do guia.txt: em nomes duplicados, vence o ID com mais programas válidos
    melhor_id: dict[str, tuple[int, int, str]] = {}
    for cid, info in canais.items():
        qtd = len(g_completo.get(cid, []))
        if qtd == 0:
            continue
        for alias in info["aliases"] + [cid]:
            chave = normalizar_nome(alias)
            if not chave:
                continue
            if chave in PREFERENCIA_ID:
                forcado = PREFERENCIA_ID[chave]
                if forcado in g_completo:
                    melhor_id[chave] = (10**9, 0, forcado)
                    continue
            pontuacao = (qtd, -len(cid))
            atual = melhor_id.get(chave)
            if atual is None or pontuacao > (atual[0], atual[1]):
                melhor_id[chave] = (pontuacao[0], pontuacao[1], cid)

    linhas_guia = [
        f"guiadetv\t{nome_norm}\t{dados[2]}"
        for nome_norm, dados in sorted(melhor_id.items())
    ]

    os.makedirs(PASTA_SAIDA, exist_ok=True)

    json_comp = json.dumps(
        {"v": 1, "gerado": agora, "g": g_completo, "m": {}},
        ensure_ascii=False,
        separators=(",", ":"),
    )
    json_leve = json.dumps(
        {"v": 1, "gerado": agora, "g": g_leve, "m": {}},
        ensure_ascii=False,
        separators=(",", ":"),
    )

    gravar_texto_atomico(os.path.join(PASTA_SAIDA, "epg.json"), json_comp)
    gravar_texto_atomico(os.path.join(PASTA_SAIDA, "epg-leve.json"), json_leve)
    gravar_texto_atomico(
        os.path.join(PASTA_SAIDA, "guia.txt"),
        "\n".join(linhas_guia) + "\n",
    )

    print(f"[ok] Canais declarados no XML: {len(canais)}")
    print(f"[ok] Canais sem <icon>: {canais_sem_icon} | Logos filtrados (webp/instáveis): {logos_filtrados}")
    print(f"[ok] Datas inválidas ignoradas (<1900): {datas_invalidas} | Avisos de grade estimada: {programas_estimados}")
    print(f"[ok] Canais com grade -> epg.json: {len(g_completo)} ({total_comp} programas)")
    print(f"[ok] Canais com grade -> epg-leve.json: {len(g_leve)} ({total_leve} programas)")
    print(f"[ok] Entradas geradas -> guia.txt: {len(linhas_guia)}")


if __name__ == "__main__":
    main()per().replace(" ", "_")
        if chave in MAPA_CATEGORIAS:
            return MAPA_CATEGORIAS[chave]
        return raw.replace("_", " ").title() if raw.isupper() else raw
    return ""


def extrair_aliases(ch_el: ET.Element) -> list[str]:
    limpos: list[str] = []
    com_ruido: list[str] = []
    for dn in ch_el.findall("display-name"):
        texto = limpar_texto(dn.text)
        if not texto:
            continue
        if ALIAS_CORROMPIDO_RE.search(texto):
            com_ruido.append(texto)
        else:
            limpos.append(texto)
    return limpos if limpos else com_ruido


def gravar_texto_atomico(caminho: str, conteudo: str) -> None:
    tmp = f"{caminho}.tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(conteudo)
    os.replace(tmp, caminho)


def remover_sobreposicoes(
    programas: list[tuple[int, int, str, str]]
) -> list[tuple[int, int, str, str]]:
    if not programas:
        return []
    programas.sort(key=lambda x: (x[0], x[1]))
    saida: list[tuple[int, int, str, str]] = []
    for ini, fim, tit, extra in programas:
        if fim <= ini:
            continue
        if saida:
            p_ini, p_fim, p_tit, p_extra = saida[-1]
            if p_ini == ini and p_fim == fim and p_tit == tit:
                continue
            if p_fim > ini:
                if ini > p_ini:
                    saida[-1] = (p_ini, ini, p_tit, p_extra)
                else:
                    if fim >= p_fim:
                        saida[-1] = (ini, fim, tit, extra)
                    continue
        saida.append((ini, fim, tit, extra))
    return saida


def processar_url(url: str, agora: int):
    print(f"[info] Baixando EPG de: {url}")
    tmp_fd, tmp_xml = tempfile.mkstemp(suffix=".xml")
    os.close(tmp_fd)

    janela_comp_ini = agora - 6 * 3600
    janela_comp_fim = agora + 72 * 3600
    janela_leve_ini = agora - 3 * 3600
    janela_leve_fim = agora + 30 * 3600

    canais: dict[str, dict] = {}
    canais_sem_icon = 0
    logos_filtrados = 0
    brutos: dict[str, list[tuple[int, int, str, str]]] = {}
    datas_invalidas = 0
    programas_estimados = 0

    try:
        baixar_e_limpar_xml(url, tmp_xml)

        with open(tmp_xml, "r", encoding="utf-8", errors="replace") as f_prev:
            preview = f_prev.read(512).strip()
        preview_low = preview.lower()
        if (
            not preview
            or not preview.startswith("<")
            or "<html" in preview_low
            or "<!doctype html" in preview_low
        ):
            raise RuntimeError(
                f"Resposta não parece XMLTV (início: {preview[:180]!r})"
            )

        root = None
        for event, elem in ET.iterparse(tmp_xml, events=("start", "end")):
            if event == "start" and root is None:
                root = elem
                continue
            if event != "end":
                continue

            tag = elem.tag.split("}", 1)[-1]
            if tag == "channel":
                cid = (elem.attrib.get("id") or "").strip()
                if cid:
                    icon_el = elem.find("icon")
                    if icon_el is None or not (icon_el.attrib.get("src") or "").strip():
                        canais_sem_icon += 1
                        logo = ""
                    else:
                        raw_logo = icon_el.attrib.get("src", "").strip()
                        logo = logo_segura(raw_logo)
                        if raw_logo and not logo:
                            logos_filtrados += 1

                    aliases = extrair_aliases(elem)
                    if cid in canais:
                        existentes = set(canais[cid]["aliases"])
                        for a in aliases:
                            if a not in existentes:
                                canais[cid]["aliases"].append(a)
                                existentes.add(a)
                        if not canais[cid]["logo"] and logo:
                            canais[cid]["logo"] = logo
                    else:
                        canais[cid] = {"aliases": aliases, "logo": logo}

                elem.clear()
                if root is not None:
                    root.clear()

            elif tag == "programme":
                cid = (elem.attrib.get("channel") or "").strip()
                if cid:
                    ini = parse_xmltv_time(elem.attrib.get("start"))
                    fim = parse_xmltv_time(elem.attrib.get("stop"))
                    if (
                        ini is not None
                        and fim is not None
                        and fim > ini
                        and fim > janela_comp_ini
                        and ini < janela_comp_fim
                    ):
                        title_el = elem.find("title")
                        titulo = limpar_texto(
                            title_el.text if title_el is not None else ""
                        )
                        if titulo:
                            ano, ano_ruim = parse_date_valida(elem)
                            if ano_ruim:
                                datas_invalidas += 1

                            desc_el = elem.find("desc")
                            desc_raw = (
                                desc_el.text
                                if desc_el is not None and desc_el.text
                                else ""
                            )
                            if (
                                "grade estimada com base no dia anterior"
                                in desc_raw.lower()
                            ):
                                programas_estimados += 1

                            cat = traduzir_categoria(elem)

                            if MODO_EXTRA == "desc":
                                partes_extra = []
                                sub = limpar_texto(elem.findtext("sub-title"))
                                ep = parse_episode_num(elem)
                                rating = parse_rating(elem)
                                desc = limpar_texto(desc_raw)
                                if sub:
                                    partes_extra.append(sub)
                                meta = " | ".join(
                                    x
                                    for x in (
                                        ep,
                                        ano,
                                        cat,
                                        f"[{rating}]" if rating else "",
                                    )
                                    if x
                                )
                                if meta:
                                    partes_extra.append(meta)
                                if desc and desc.lower() != "nspor":
                                    partes_extra.append(desc)
                                extra = " — ".join(partes_extra)[:320]
                            else:
                                extra = cat

                            brutos.setdefault(cid, []).append((ini, fim, titulo, extra))

                elem.clear()
                if root is not None:
                    root.clear()
    finally:
        if os.path.exists(tmp_xml):
            os.remove(tmp_xml)

    g_completo: dict[str, list[list]] = {}
    g_leve: dict[str, list[list]] = {}
    total_comp = 0
    total_leve = 0

    for cid, lista in sorted(brutos.items()):
        limpa = remover_sobreposicoes(lista)
        if not limpa:
            continue
        g_completo[cid] = [[ini, fim, tit, extra] for ini, fim, tit, extra in limpa]
        total_comp += len(g_completo[cid])

        leve_itens = [
            [ini, fim, tit]
            for ini, fim, tit, _ in limpa
            if fim > janela_leve_ini and ini < janela_leve_fim
        ]
        if leve_itens:
            g_leve[cid] = leve_itens
            total_leve += len(leve_itens)

    if not g_leve:
        raise RuntimeError(
            f"Nenhum programa válido na janela (-3h/+30h) em {url} "
            f"(canais XML: {len(canais)} | programas em 72h: {total_comp})"
        )

    return (
        canais,
        canais_sem_icon,
        logos_filtrados,
        datas_invalidas,
        programas_estimados,
        g_completo,
        g_leve,
        total_comp,
        total_leve,
    )


def main() -> None:
    agora = int(time.time())
    urls: list[str] = []
    for u in (EPG_URL, EPG_FALLBACK_URL):
        if u and u not in urls:
            urls.append(u)

    if not urls:
        print("[erro] Nenhuma URL de EPG configurada.")
        sys.exit(1)

    resultado = None
    url_usada = ""
    for url in urls:
        try:
            resultado = processar_url(url, agora)
            url_usada = url
            break
        except (RuntimeError, ET.ParseError, OSError, ValueError) as exc:
            print(f"[aviso] Fonte falhou ({url}): {exc}")

    if resultado is None:
        print("[erro] Nenhuma fonte EPG funcionou. Mantendo arquivos antigos.")
        sys.exit(1)

    (
        canais,
        canais_sem_icon,
        logos_filtrados,
        datas_invalidas,
        programas_estimados,
        g_completo,
        g_leve,
        total_comp,
        total_leve,
    ) = resultado

    # Mapeamento do guia.txt: em nomes duplicados, vence o ID com mais programas válidos
    melhor_id: dict[str, tuple[int, int, str]] = {}
    for cid, info in canais.items():
        qtd = len(g_completo.get(cid, []))
        if qtd == 0:
            continue
        for alias in info["aliases"] + [cid]:
            chave = normalizar_nome(alias)
            if not chave:
                continue
            if chave in PREFERENCIA_ID:
                forcado = PREFERENCIA_ID[chave]
                if forcado in g_completo:
                    melhor_id[chave] = (10**9, 0, forcado)
                    continue
            pontuacao = (qtd, -len(cid))
            atual = melhor_id.get(chave)
            if atual is None or pontuacao > (atual[0], atual[1]):
                melhor_id[chave] = (pontuacao[0], pontuacao[1], cid)

    for nome_manual, cid_forcado in PREFERENCIA_ID.items():
        chave = normalizar_nome(nome_manual)
        if chave and cid_forcado in g_completo:
            melhor_id[chave] = (10**9, 0, cid_forcado)

    linhas_guia = [
        f"guiadetv\t{nome_norm}\t{dados[2]}"
        for nome_norm, dados in sorted(melhor_id.items())
    ]

    os.makedirs(PASTA_SAIDA, exist_ok=True)

    json_comp = json.dumps(
        {"v": 1, "gerado": agora, "g": g_completo, "m": {}},
        ensure_ascii=False,
        separators=(",", ":"),
    )
    json_leve = json.dumps(
        {"v": 1, "gerado": agora, "g": g_leve, "m": {}},
        ensure_ascii=False,
        separators=(",", ":"),
    )

    gravar_texto_atomico(os.path.join(PASTA_SAIDA, "epg.json"), json_comp)
    gravar_texto_atomico(os.path.join(PASTA_SAIDA, "epg-leve.json"), json_leve)
    gravar_texto_atomico(
        os.path.join(PASTA_SAIDA, "guia.txt"),
        "\n".join(linhas_guia) + "\n",
    )

    print(f"[ok] Fonte utilizada: {url_usada}")
    print(f"[ok] Canais declarados no XML: {len(canais)}")
    print(
        f"[ok] Canais sem <icon>: {canais_sem_icon} | "
        f"Logos filtrados (webp/instáveis): {logos_filtrados}"
    )
    print(
        f"[ok] Datas inválidas ignoradas (<1900): {datas_invalidas} | "
        f"Avisos de grade estimada: {programas_estimados}"
    )
    print(
        f"[ok] Canais com grade -> epg.json: {len(g_completo)} ({total_comp} programas)"
    )
    print(
        f"[ok] Canais com grade -> epg-leve.json: {len(g_leve)} ({total_leve} programas)"
    )
    print(f"[ok] Entradas geradas -> guia.txt: {len(linhas_guia)}")


if __name__ == "__main__":
    main()
