import json
import re
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import parse_qs

M3U_URLS = [
    "https://raw.githubusercontent.com/Ramys/Iptv-Brasil-2027/refs/heads/master/S%C3%B3-Canais%20(2).m3u8",
    "http://m3u4u.com/m3u/w16vy57gvdc922e4y39p",
]

# Troque para True se não quiser incluir os canais da categoria Adulto
IGNORAR_ADULTO = False

XML_FILE = Path("epg-main-lite.xml")
OUT_DIR = Path("canais")
OUT_DIR.mkdir(exist_ok=True)
CATALOGO_FILE = OUT_DIR / "catalogo.txt"
EPG_FILE = OUT_DIR / "epg.json"
GUIA_FILE = OUT_DIR / "guia.txt"

ATTR_RE = re.compile(r'([\w-]+)\s*=\s*"([^"]*)"')
PREFIXO_GRUPO_RE = re.compile(r'^(?:canais|especial)\s*(?:⫸|\|)\s*', re.IGNORECASE)
H265_RE = re.compile(r'[\[\(]?\bH\.?265\b[\]\)]?', re.IGNORECASE)
ALT_RE = re.compile(r'(?:\(\s*BR2\s*\)|\[\s*P\s*\]|²)', re.IGNORECASE)
QUAL_RE = re.compile(r'[\[\(]?\b(4K|UHD|FHD|FULL\s*HD|HD|SD)\b[\]\)]?', re.IGNORECASE)
KEY_RE = re.compile(r'^[0-9a-fA-F]{32}:[0-9a-fA-F]{32}$')
GENERIC_LOGO_RE = re.compile(
    r'(?:/(?:fhd|hd|sd|h265)\.(?:png|jpg|jpeg|webp)$|/logo-nova)',
    re.IGNORECASE,
)

# Ordem importa: "globoplay" precisa vir antes de "globo", e "24h" antes de "desenho"/"serie"
REGRAS_CATEGORIA = [
    (("adult", "xxx", "18+"), "Adulto"),
    (("pluto",), "Pluto TV"),
    (("24h", "24 h", "24 hora"), "24 Horas"),
    (("globoplay",), "Variedades"),
    (("uhd 4k", "abert", "globo", "rede record", "rede sbt", "rede band"), "TV Aberta"),
    ((
        "esport", "sport", "sportv", "premiere", "espn", "tnt sports",
        "dazn", "prime video", "max disney", "paramount", "nba", "nfl",
        "ufc", "goat", "caze", "estaduais", "ppv",
    ), "Esportes"),
    (("notic", "news"), "Notícias"),
    (("infantil", "kids", "desenho"), "Infantil"),
    (("docum",), "Documentários"),
    (("filme", "serie", "hbo", "telecine", "cine sky"), "Filmes e Séries"),
    (("music",), "Músicas"),
    (("varied", "religios", "sbt"), "Variedades"),
]

EPG_ID_CORRECOES = {
    "aande.br": "ae.br",
    "discoverchannel.br": "discoverychannel.br",
    "gloobinho.bt": "gloobinho.br",
}

EPG_NAME_ALIASES = {
    "h2": ["history 2"],
    "universal studio": ["studio universal"],
    "jovem pan": ["jovem pan news"],
    "warner": ["warner channel", "warner tv"],
    "sony channel": ["sony channel", "canal sony", "sony"],
    "canal sony": ["sony channel", "sony"],
    "tv5 monde": ["tv5monde", "tv5 monde"],
    "sabor arte": ["sabor e arte", "sabor arte", "saborandarte"],
    "espn 2": ["espn 2", "espn2"],
    "espn 3": ["espn 3", "espn3"],
    "espn 4": ["espn 4", "espn4"],
    "espn 5": ["espn 5", "espn5"],
    "espn 6": ["espn 6", "espn6"],
    "globo rj": ["globo rio de janeiro", "tv globo rio de janeiro"],
    "globo sp": ["globo sao paulo", "tv globo sao paulo"],
    "globo brasilia": ["globo brasilia", "tv globo brasilia"],
    "globo minas": ["globo minas", "tv globo minas"],
    "globo nordeste": ["globo nordeste", "tv globo nordeste"],
    "record sp": ["record", "record tv"],
    "band sp": ["band", "band sao paulo"],
    "sbt sp": ["sbt", "sbt sao paulo"],
    "redetv": ["rede tv", "redetv"],
    "canal off": ["off", "canal off"],
    "viva": ["viva", "globoplay novelas"],
    "e": ["e", "e entertainment"],
    "cnn internacional": ["cnn international"],
    "discovery home health": ["discovery home health", "discovery h h"],
    "investigacao discovery": ["id", "investigacao discovery"],
    "usa": ["usa", "usa network"],
}

CANON_EXATO = {
    "off": "canal off",
    "h2": "history 2",
    "rede tv": "redetv",
    "universal studio": "studio universal",
    "canal sony": "sony channel",
    "sony": "sony channel",
    "tv5monde": "tv5 monde",
    "sbt jornal pe": "sbt jornal recife",
    "globo tv nordeste": "globo nordeste",
    "globo tv verdes mares": "globo verdes mares",
    "globo rede bahia": "globo bahia",
    "globo tv bahia": "globo bahia",
    "globo rbs tv porto alegre": "globo rbs porto alegre",
    "globo rpc tv curitiba": "globo rpc curitiba",
    "globo tv gazeta vitoria es": "globo tv gazeta vitoria",
    "globo tv vang s j campos": "globo tv vanguarda s j campos",
    "globo tv vanguarda s j dos campos": "globo tv vanguarda s j campos",
    "globo tv integ juiz de fora": "globo tv integracao juiz de fora",
    "globo tv integ araxa": "globo tv integracao araxa",
}


def baixar_m3u(url: str) -> str:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0"},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        dados = resp.read()
    try:
        return dados.decode("utf-8-sig")
    except UnicodeDecodeError:
        return dados.decode("latin-1", errors="replace")


def encontrar_xml():
    if XML_FILE.exists():
        return XML_FILE
    xmls = sorted(Path(".").glob("*.xml"))
    return xmls[0] if xmls else None


def normalizar(nome: str) -> str:
    sem_acento = "".join(
        c for c in unicodedata.normalize("NFKD", nome)
        if not unicodedata.combining(c)
    )
    return re.sub(r"[^a-z0-9]+", " ", sem_acento.lower()).strip()


def normalizar_id(tid: str) -> str:
    sem_acento = "".join(
        c for c in unicodedata.normalize("NFKD", tid)
        if not unicodedata.combining(c)
    )
    return sem_acento.lower().strip()


def canonizar_nome(nome: str) -> str:
    norm = normalizar(nome)
    if norm.endswith(" globo") and not norm.startswith("globo "):
        norm = "globo " + norm[:-6].strip()
    norm = re.sub(r"^band tv ", "band ", norm)
    norm = re.sub(r"^sbt tv ", "sbt ", norm)
    norm = re.sub(r"^record tv ", "record ", norm)
    norm = re.sub(r"\bespn\s*([2-6])\b", r"espn \1", norm)
    norm = norm.replace("band sports", "bandsports")
    norm = norm.replace("discovery h h", "discovery home health")
    return CANON_EXATO.get(norm, norm)


def mapear_categoria(grupo: str) -> str:
    if not grupo:
        return ""
    limpo = PREFIXO_GRUPO_RE.sub("", grupo.strip())
    norm = normalizar(limpo)
    for termos, destino in REGRAS_CATEGORIA:
        if any(t in norm for t in termos):
            return destino
    return limpo


def separar_extinf(linha: str):
    em_aspas = False
    for i, ch in enumerate(linha):
        if ch == '"':
            em_aspas = not em_aspas
        elif ch == "," and not em_aspas:
            cabecalho, titulo = linha[:i], linha[i + 1:]
            attrs = {k.lower(): v.strip() for k, v in ATTR_RE.findall(cabecalho)}
            return attrs, titulo.strip()
    attrs = {k.lower(): v.strip() for k, v in ATTR_RE.findall(linha)}
    return attrs, ""


def extrair_nome_e_flags(titulo: str):
    h265 = bool(H265_RE.search(titulo))
    alt = bool(ALT_RE.search(titulo))

    qual = ""
    for item in QUAL_RE.findall(titulo):
        token = re.sub(r"\s+", " ", item.upper()).strip()
        if token in ("4K", "UHD"):
            qual = "4K"
        elif token in ("FHD", "FULL HD") and qual != "4K":
            qual = "FHD"
        elif token == "HD" and qual not in ("4K", "FHD"):
            qual = "HD"
        elif token == "SD" and not qual:
            qual = "SD"

    limpo = H265_RE.sub(" ", titulo)
    limpo = ALT_RE.sub(" ", limpo)
    limpo = QUAL_RE.sub(" ", limpo)
    limpo = re.sub(r"\s+", " ", limpo).strip(" -|/")
    return (limpo if limpo else titulo.strip()), qual, h265, alt


def limpar_url_e_headers(url_bruta: str):
    url = url_bruta.strip()
    ua = ""
    ref = ""
    if "|" in url:
        url, extra = url.split("|", 1)
        url = url.strip()
        for k, vals in parse_qs(extra, keep_blank_values=False).items():
            kl = k.lower()
            if kl == "user-agent" and vals:
                ua = vals[0].strip()
            elif kl in ("referer", "referrer") and vals:
                ref = vals[0].strip()
    return url, ua, ref


def pontuar_logo(url: str) -> int:
    if not url.startswith("https://"):
        return 0
    if GENERIC_LOGO_RE.search(url):
        return 1
    return 2


def prioridade_fonte(f: dict):
    qual_rank = {"FHD": 0, "HD": 1, "": 2, "4K": 3, "SD": 4}.get(f["qualidade"], 2)
    proto_rank = 0 if f["url"].startswith("https://") else 1
    return (1 if f["h265"] else 0, qual_rank, 1 if f["alt"] else 0, proto_rank)


def filtrar_tvg_id(tid: str, chave_canal: str) -> str:
    t = normalizar_id(tid)
    if not t:
        return ""
    t = EPG_ID_CORRECOES.get(t, t)
    if t == "agromais.br" and "agro" not in chave_canal:
        return ""
    if t == "globonews.br" and not ("globo" in chave_canal and "news" in chave_canal):
        return ""
    if t == "recordtvbrasilia.br" and "news" in chave_canal:
        return ""
    if t == "espn.br" and re.search(r"\bespn\s*[2-6]\b", chave_canal):
        return ""
    if t == "futura.br" and not re.search(r"\bfutura\b", chave_canal):
        return ""
    return t


# Lê ícones HTTPS do arquivo EPG XML (quando presente)
xml_icons = {}
xml_encontrado = encontrar_xml()
if xml_encontrado is not None:
    try:
        root = ET.parse(xml_encontrado).getroot()
        for ch in root.findall("channel"):
            cid = ch.attrib.get("id", "").strip()
            icon_el = ch.find("icon")
            if cid and icon_el is not None:
                src = icon_el.attrib.get("src", "").strip()
                if src.startswith("https://"):
                    xml_icons[cid] = src
    except ET.ParseError:
        pass

canais = {}
ordem = []
listas_ok = 0

for url_m3u in M3U_URLS:
    try:
        conteudo_m3u = baixar_m3u(url_m3u)
    except Exception as erro:
        print(f"AVISO: não foi possível baixar {url_m3u}: {erro}")
        continue

    if "#EXTM3U" not in conteudo_m3u and "#EXTINF" not in conteudo_m3u:
        print(f"AVISO: resposta sem canais em {url_m3u}")
        continue

    listas_ok += 1
    extinf_atual = None
    ua_atual = ""
    ref_atual = ""
    chave_atual = ""

    for linha_raw in conteudo_m3u.splitlines():
        linha = linha_raw.strip()
        if not linha:
            continue

        if linha.startswith("#EXTINF"):
            extinf_atual = separar_extinf(linha)
            ua_atual = ""
            ref_atual = ""
            chave_atual = ""
            continue

        if linha.startswith("#EXTVLCOPT:"):
            opt = linha.split(":", 1)[1].strip()
            if "=" in opt:
                k, v = opt.split("=", 1)
                kl = k.strip().lower()
                if kl == "http-user-agent":
                    ua_atual = v.strip()
                elif kl in ("http-referrer", "http-referer"):
                    ref_atual = v.strip()
            continue

        if linha.startswith("#KODIPROP:"):
            prop = linha.split(":", 1)[1].strip()
            if "=" in prop:
                k, v = prop.split("=", 1)
                if k.strip().lower() == "inputstream.adaptive.license_key":
                    val = v.strip()
                    if KEY_RE.match(val):
                        chave_atual = val
            continue

        if linha.startswith("#") or extinf_atual is None:
            continue

        url, ua_url, ref_url = limpar_url_e_headers(linha)
        attrs, titulo_raw = extinf_atual
        ua = ua_atual or ua_url
        ref = ref_atual or ref_url
        chave = chave_atual

        extinf_atual = None
        ua_atual = ""
        ref_atual = ""
        chave_atual = ""

        if not url.startswith(("http://", "https://")):
            continue

        titulo = titulo_raw or attrs.get("tvg-name", "").strip()
        if not titulo:
            continue

        categoria = mapear_categoria(attrs.get("group-title", ""))
        if IGNORAR_ADULTO and categoria == "Adulto":
            continue

        nome_canal, qualidade, h265, alt = extrair_nome_e_flags(titulo)
        chave_canal = canonizar_nome(nome_canal)
        if not chave_canal:
            continue

        logo = attrs.get("tvg-logo", "").strip()
        tvg_id = filtrar_tvg_id(attrs.get("tvg-id", ""), chave_canal)
        tvg_name = attrs.get("tvg-name", "").strip()

        if chave_canal not in canais:
            canais[chave_canal] = {
                "nome": nome_canal,
                "logo": logo if logo.startswith("https://") else "",
                "logo_score": pontuar_logo(logo),
                "categoria": categoria,
                "tvg_ids": [],
                "tvg_names": [],
                "fontes": [],
                "urls_vistas": set(),
            }
            ordem.append(chave_canal)
        else:
            item = canais[chave_canal]
            if item["nome"].isupper() and not nome_canal.isupper():
                item["nome"] = nome_canal
            novo_score = pontuar_logo(logo)
            if novo_score > item["logo_score"]:
                item["logo"] = logo
                item["logo_score"] = novo_score
            if categoria and (not item["categoria"] or (item["categoria"] == "Variedades" and categoria != "Variedades")):
                item["categoria"] = categoria

        item = canais[chave_canal]
        if tvg_id and tvg_id not in item["tvg_ids"]:
            item["tvg_ids"].append(tvg_id)
        if tvg_name and tvg_name not in item["tvg_names"]:
            item["tvg_names"].append(tvg_name)

        if url not in item["urls_vistas"]:
            item["urls_vistas"].add(url)
            item["fontes"].append({
                "url": url,
                "qualidade": qualidade,
                "h265": h265,
                "alt": alt,
                "referer": ref,
                "agente": ua,
                "chave": chave,
            })

if not ordem:
    raise SystemExit("Nenhum canal válido encontrado nas listas M3U8 online.")

# Casamento com epg.json e guia.txt + uso dos logos do XML
aliases_extras = []
if EPG_FILE.exists():
    epg_data = json.loads(EPG_FILE.read_text(encoding="utf-8"))
    epg_keys = {normalizar_id(k): k for k in epg_data.get("g", {})}
    guia_map = {}
    linhas_guia = []

    if GUIA_FILE.exists():
        for ln in GUIA_FILE.read_text(encoding="utf-8").splitlines():
            partes = ln.split("\t")
            if len(partes) == 3 and partes[0] == "guiadetv":
                guia_map[partes[1]] = partes[2]
            linhas_guia.append(ln)

    for chave_canal in ordem:
        item = canais[chave_canal]
        norm_nome = normalizar(item["nome"])
        alvo = guia_map.get(chave_canal) or guia_map.get(norm_nome)

        if not alvo:
            for cand in EPG_NAME_ALIASES.get(chave_canal, []):
                if cand in guia_map:
                    alvo = guia_map[cand]
                    break

        if not alvo:
            for tn in item["tvg_names"]:
                tnn = normalizar(tn)
                if tnn in guia_map:
                    alvo = guia_map[tnn]
                    break

        if not alvo:
            for tid in item["tvg_ids"]:
                if tid in epg_keys:
                    alvo = epg_keys[tid]
                    break

        if alvo:
            if alvo in xml_icons:
                item["logo"] = xml_icons[alvo]
            for chave_alias in {chave_canal, norm_nome}:
                if chave_alias and chave_alias not in guia_map:
                    guia_map[chave_alias] = alvo
                    aliases_extras.append(f"guiadetv\t{chave_alias}\t{alvo}")

    if aliases_extras:
        with GUIA_FILE.open("w", encoding="utf-8", newline="\n") as g:
            g.write("\n".join(linhas_guia + aliases_extras) + "\n")

blocos = []
for chave_canal in ordem:
    item = canais[chave_canal]
    fontes_ordenadas = sorted(item["fontes"], key=prioridade_fonte)

    linhas = [f"canal: {item['nome']}"]
    if item["logo"].startswith("https://"):
        linhas.append(f"logo: {item['logo']}")
    if item["categoria"]:
        linhas.append(f"categoria: {item['categoria']}")

    for idx, f in enumerate(fontes_ordenadas):
        detalhes = []
        if f["qualidade"]:
            detalhes.append(f["qualidade"])
        if f["h265"]:
            detalhes.append("H.265")
        if f["alt"]:
            detalhes.append("Alt")
        base = "Principal" if idx == 0 else f"Reserva {idx}"
        rotulo = f"{base} ({' '.join(detalhes)})" if detalhes else base

        linhas.append(f"fonte: {f['url']}")
        linhas.append(f"nome: {rotulo}")
        if f["qualidade"]:
            linhas.append(f"qualidade: {f['qualidade']}")
        if f["referer"]:
            linhas.append(f"referer: {f['referer']}")
        if f["agente"]:
            linhas.append(f"agente: {f['agente']}")
        if f["chave"]:
            linhas.append(f"chave: {f['chave']}")

    blocos.append("\n".join(linhas))

with CATALOGO_FILE.open("w", encoding="utf-8", newline="\n") as out:
    out.write("\n\n".join(blocos) + "\n")

print(
    f"OK! Listas lidas: {listas_ok}/{len(M3U_URLS)} | "
    f"Canais no catalogo.txt: {len(ordem)} | "
    f"Aliases extras no guia.txt: {len(aliases_extras)}"
)
        return cat
    cat_nome = classificar_texto(nome_canal)
    if cat_nome:
        return cat_nome
    return "Variedades"


def baixar_m3u(url: str, tentativas: int = 3, timeout: int = 90) -> str:
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/126.0.0.0 Safari/537.36"
        ),
        "Accept": "*/*",
    }
    raw_fd, raw_path = tempfile.mkstemp(suffix=".m3u.raw")
    os.close(raw_fd)
    ultimo_erro = None
    try:
        for i in range(1, tentativas + 1):
            try:
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    status = getattr(resp, "status", "?")
                    ctype = resp.headers.get("Content-Type", "")
                    with open(raw_path, "wb") as f_raw:
                        shutil.copyfileobj(resp, f_raw, length=1024 * 1024)

                tamanho = os.path.getsize(raw_path)
                print(
                    f"[info] HTTP {status} | Content-Type: {ctype or '-'} | "
                    f"Bytes: {tamanho}"
                )
                if tamanho == 0:
                    raise RuntimeError("Lista M3U vazia (0 bytes)")

                with open(raw_path, "rb") as f_in:
                    dados = f_in.read()

                if dados[:2] == b"\x1f\x8b":
                    dados = gzip.decompress(dados)

                try:
                    texto = dados.decode("utf-8-sig")
                except UnicodeDecodeError:
                    texto = dados.decode("latin-1", errors="replace")

                inicio = texto.lstrip()[:400].lower()
                if (
                    "<html" in inicio
                    or "<!doctype html" in inicio
                    or "#extinf" not in texto.lower()
                ):
                    raise RuntimeError(
                        f"Resposta não parece lista M3U válida (início: {texto.lstrip()[:160]!r})"
                    )
                return texto
            except (
                urllib.error.URLError,
                http.client.HTTPException,
                TimeoutError,
                OSError,
                EOFError,
                gzip.BadGzipFile,
                RuntimeError,
            ) as exc:
                ultimo_erro = exc
                print(f"[aviso] Tentativa {i}/{tentativas} falhou: {exc}")
                if i < tentativas:
                    time.sleep(3 * i)
        raise RuntimeError(f"Não foi possível baixar {url}: {ultimo_erro}")
    finally:
        if os.path.exists(raw_path):
            os.remove(raw_path)


def split_extinf(linha: str) -> tuple[dict[str, str], str]:
    in_quote: str | None = None
    comma_idx = -1
    for i, ch in enumerate(linha):
        if ch in ('"', "'"):
            if in_quote is None:
                in_quote = ch
            elif in_quote == ch:
                in_quote = None
        elif ch == "," and in_quote is None:
            comma_idx = i
            break
    if comma_idx == -1:
        return {}, ""
    cabecalho = linha[:comma_idx]
    nome = linha[comma_idx + 1 :].strip()
    attrs: dict[str, str] = {}
    for m in ATTR_RE.finditer(cabecalho):
        chave = m.group(1).lower()
        valor = m.group(2) if m.group(2) is not None else m.group(3)
        attrs[chave] = limpar_texto(valor)
    return attrs, limpar_texto(nome)


def parse_m3u(texto: str) -> list[dict]:
    itens: list[dict] = []
    extinf_atual: str | None = None
    extgrp_atual = ""
    ua_atual = ""
    ref_atual = ""
    chave_atual = ""

    def resetar():
        nonlocal extinf_atual, extgrp_atual, ua_atual, ref_atual, chave_atual
        extinf_atual = None
        extgrp_atual = ""
        ua_atual = ""
        ref_atual = ""
        chave_atual = ""

    for raw_line in texto.splitlines():
        linha = raw_line.strip()
        if not linha or linha.upper().startswith("#EXTM3U"):
            continue
        upper = linha.upper()
        if upper.startswith("#EXTINF:"):
            resetar()
            extinf_atual = linha
        elif upper.startswith("#EXTGRP:") and extinf_atual:
            extgrp_atual = limpar_texto(linha.split(":", 1)[1])
        elif upper.startswith("#EXTVLCOPT:") and extinf_atual:
            opt = linha.split(":", 1)[1].strip()
            if "=" in opt:
                k, v = opt.split("=", 1)
                k_low = k.strip().lower()
                if k_low == "http-user-agent":
                    ua_atual = limpar_texto(v)
                elif k_low in ("http-referrer", "http-referer"):
                    ref_atual = limpar_texto(v)
        elif upper.startswith("#KODIPROP:") and extinf_atual:
            prop = linha.split(":", 1)[1].strip()
            if "=" in prop:
                k, v = prop.split("=", 1)
                if k.strip().lower() == "inputstream.adaptive.license_key":
                    ck = parse_clearkey(v)
                    if ck:
                        chave_atual = ck
        elif linha.startswith("#"):
            continue
        elif extinf_atual:
            url, ua_pipe, ref_pipe = dividir_url_e_cabecalhos(linha)
            if url.startswith(("http://", "https://")) and not re.search(r"\s", url):
                attrs, nome_disp = split_extinf(extinf_atual)
                itens.append(
                    {
                        "nome_bruto": nome_disp or attrs.get("tvg-name", ""),
                        "tvg_name": attrs.get("tvg-name", ""),
                        "tvg_id": attrs.get("tvg-id", ""),
                        "logo": logo_segura(attrs.get("tvg-logo", "")),
                        "grupo": attrs.get("group-title", "") or extgrp_atual,
                        "url": url,
                        "agente": ua_pipe or ua_atual,
                        "referer": ref_pipe or ref_atual,
                        "chave": chave_atual,
                    }
                )
            resetar()

    return itens


def carregar_guia_existente(pasta: str) -> tuple[set[str], set[str]]:
    caminho = os.path.join(pasta, "guia.txt")
    nomes: set[str] = set()
    ids: set[str] = set()
    if not os.path.exists(caminho):
        return nomes, ids
    with open(caminho, "r", encoding="utf-8", errors="replace") as f:
        for linha in f:
            partes = linha.rstrip("\n").split("\t")
            if len(partes) >= 3:
                nomes.add(partes[1].strip().lower())
                ids.add(partes[2].strip().lower())
    return nomes, ids


def gravar_texto_atomico(caminho: str, conteudo: str) -> None:
    tmp = f"{caminho}.tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(conteudo)
    os.replace(tmp, caminho)


def obter_lista_urls() -> list[str]:
    urls: list[str] = []
    for pedaco in re.split(r"[\n,;]+", M3U_URLS_RAW):
        u = pedaco.strip()
        if u and u not in urls:
            urls.append(u)
    return urls


def main() -> None:
    urls = obter_lista_urls()
    if not urls:
        print("[erro] Nenhuma URL M3U configurada.")
        sys.exit(1)

    entradas: list[dict] = []
    fontes_ok = 0
    for url in urls:
        print(f"[info] Baixando M3U de: {url}")
        try:
            texto = baixar_m3u(url)
            lidas = parse_m3u(texto)
            print(f"[ok] {len(lidas)} entradas lidas de {url}")
            entradas.extend(lidas)
            fontes_ok += 1
        except (RuntimeError, OSError, ValueError) as exc:
            print(f"[aviso] Fonte M3U falhou ({url}): {exc}")

    if fontes_ok == 0 or not entradas:
        print("[erro] Nenhuma lista M3U válida carregada. Mantendo catalogo.txt atual.")
        sys.exit(1)

    canais: dict[str, dict] = {}
    urls_vistas: set[str] = set()
    descartados = Counter()

    for idx, item in enumerate(entradas):
        nome_bruto = item["nome_bruto"]
        url = item["url"]
        if not nome_bruto:
            descartados["sem_nome"] += 1
            continue

        path_low = urllib.parse.urlparse(url).path.lower()
        if IGNORAR_VOD and (
            path_low.endswith(EXT_VOD)
            or "/movie/" in path_low
            or "/series/" in path_low
        ):
            descartados["vod"] += 1
            continue

        if IGNORAR_RADIOS and (
            path_low.endswith(EXT_AUDIO)
            or RADIO_RE.search(nome_bruto)
            or RADIO_RE.search(item["grupo"])
        ):
            descartados["radio"] += 1
            continue

        qualidade = detectar_qualidade(nome_bruto) or detectar_qualidade(
            item["tvg_name"]
        )
        nome_limpo = limpar_nome_exibicao(nome_bruto)
        chave = normalizar_nome(nome_limpo)
        if not chave:
            descartados["chave_vazia"] += 1
            continue

        categoria = mapear_categoria(item["grupo"], nome_limpo)
        if IGNORAR_ADULTO and categoria == "Adulto":
            descartados["adulto"] += 1
            continue
        if IGNORAR_24H and (
            categoria == "24 Horas" or H24_RE.search(nome_bruto)
        ):
            descartados["24h"] += 1
            continue

        if url in urls_vistas:
            descartados["url_duplicada"] += 1
            continue
        urls_vistas.add(url)

        fonte = {
            "url": url,
            "qualidade": qualidade,
            "referer": item["referer"],
            "agente": item["agente"],
            "chave": item["chave"],
            "ordem": idx,
        }

        if chave not in canais:
            canais[chave] = {
                "nome": nome_limpo,
                "logo": item["logo"],
                "categoria": categoria,
                "tvg_ids": {item["tvg_id"].lower()} if item["tvg_id"] else set(),
                "fontes": [fonte],
            }
        else:
            ch = canais[chave]
            if not ch["logo"] and item["logo"]:
                ch["logo"] = item["logo"]
            if item["tvg_id"]:
                ch["tvg_ids"].add(item["tvg_id"].lower())
            if ch["categoria"] == "Variedades" and categoria != "Variedades":
                ch["categoria"] = categoria
            ch["fontes"].append(fonte)

    if not canais:
        print(
            "[erro] Nenhum canal sobrou após os filtros. Mantendo catalogo.txt atual."
        )
        sys.exit(1)

    canais_ordenados = sorted(
        canais.items(),
        key=lambda kv: (
            ORDEM_CATEGORIAS.get(kv[1]["categoria"], 99),
            kv[0],
        ),
    )

    blocos: list[str] = []
    total_fontes = 0
    cont_cat = Counter()
    guia_nomes, guia_ids = carregar_guia_existente(PASTA_SAIDA)
    com_guia = 0
    sem_guia_exemplos: list[str] = []

    for chave, ch in canais_ordenados:
        fontes_ord = sorted(
            ch["fontes"],
            key=lambda f: (
                ORDEM_QUALIDADE.get(f["qualidade"], 1),
                1 if f["url"].startswith("https://") else 0,
                -f["ordem"],
            ),
            reverse=True,
        )

        linhas = [f"canal: {ch['nome']}"]
        if ch["logo"]:
            linhas.append(f"logo: {ch['logo']}")
        linhas.append(f"categoria: {ch['categoria']}")

        for pos, f in enumerate(fontes_ord):
            rotulo = "Principal" if pos == 0 else f"Reserva {pos}"
            linhas.append(f"fonte: {f['url']}")
            linhas.append(f"nome: {rotulo}")
            if f["qualidade"]:
                linhas.append(f"qualidade: {f['qualidade']}")
            if f["referer"]:
                linhas.append(f"referer: {f['referer']}")
            if f["agente"]:
                linhas.append(f"agente: {f['agente']}")
            if f["chave"]:
                linhas.append(f"chave: {f['chave']}")
            total_fontes += 1

        blocos.append("\n".join(linhas))
        cont_cat[ch["categoria"]] += 1

        if guia_nomes or guia_ids:
            if chave in guia_nomes or any(tid in guia_ids for tid in ch["tvg_ids"]):
                com_guia += 1
            elif len(sem_guia_exemplos) < 10:
                sem_guia_exemplos.append(ch["nome"])

    os.makedirs(PASTA_SAIDA, exist_ok=True)
    conteudo = "\n\n".join(blocos) + "\n"
    gravar_texto_atomico(os.path.join(PASTA_SAIDA, "catalogo.txt"), conteudo)

    print(f"[ok] Canais gerados: {len(canais_ordenados)} | Fontes totais: {total_fontes}")
    print(f"[ok] Descartados: {dict(descartados)}")
    print(f"[ok] Categorias: {dict(cont_cat)}")
    if guia_nomes or guia_ids:
        print(f"[ok] Casamento estimado com guia.txt: {com_guia}/{len(canais_ordenados)}")
        if sem_guia_exemplos:
            print(f"[info] Exemplos sem match no guia.txt: {', '.join(sem_guia_exemplos)}")


if __name__ == "__main__":
    main()
