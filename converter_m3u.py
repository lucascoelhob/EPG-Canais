import base64
import binascii
import gzip
import http.client
import json
import os
import re
import shutil
import sys
import tempfile
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter

# Aceita uma ou mais URLs separadas por vírgula ou quebra de linha.
M3U_URLS_RAW = (
    os.environ.get("M3U_URLS")
    or os.environ.get("M3U_URL")
    or "http://m3u4u.com/m3u/69wkngw8g7ux9q18nq8g"
).strip()

PASTA_SAIDA = os.environ.get("PASTA_SAIDA", "canais").strip()
LIMPAR_EMOJIS = os.environ.get("LIMPAR_EMOJIS", "1") == "1"
IGNORAR_WEBP = os.environ.get("IGNORAR_WEBP", "1") == "1"
IGNORAR_ADULTO = os.environ.get("IGNORAR_ADULTO", "1") == "1"
IGNORAR_RADIOS = os.environ.get("IGNORAR_RADIOS", "1") == "1"
IGNORAR_24H = os.environ.get("IGNORAR_24H", "0") == "1"
IGNORAR_VOD = os.environ.get("IGNORAR_VOD", "1") == "1"

HOSTS_INSTAVEIS = (
    "googleplusimages.com",
    "encrypted-tbn0.gstatic.com",
    "iptv-epg.org",
    "i.imgur.com",
)

ORDEM_CATEGORIAS = {
    "TV Aberta": 0,
    "Filmes e Séries": 1,
    "Esportes": 2,
    "Notícias": 3,
    "Infantil": 4,
    "Documentários": 5,
    "Pluto TV": 6,
    "24 Horas": 7,
    "Variedades": 8,
    "Músicas": 9,
    "Adulto": 10,
}

ORDEM_QUALIDADE = {
    "4K": 4,
    "FHD": 3,
    "HD": 2,
    "": 1,
    "SD": 0,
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

ATTR_RE = re.compile(r'([a-zA-Z0-9_-]+)\s*=\s*(?:"([^"]*)"|\'([^\']*)\')')

PREFIXO_PAIS_RE = re.compile(
    r"^(?:\[?\s*(?:BR|BRA|BRASIL|PT|PT-BR)\s*\]?\s*[:|\-–—]\s*|\[(?:BR|BRA|BRASIL|PT|PT-BR)\]\s+)",
    re.IGNORECASE,
)
TAG_COLCHETE_RUIDO_RE = re.compile(
    r"[\[\(][^\]\)]*\b("
    r"4k|uhd|fhd|full\s*hd|hd|sd|h\.?\s*265|h\.?\s*264|hevc|avc|"
    r"2160p|1080p|720p|480p|360p|backup|alt|alternativo|"
    r"opc(?:ao|ão)?\s*\d*|link\s*\d*|server\s*\d*|servidor\s*\d*|fonte\s*\d*|"
    r"br|bra|pt|leg|legendado|dub|dublado|dual|multi"
    r")\b[^\]\)]*[\]\)]",
    re.IGNORECASE,
)
TAG_SOLTA_RUIDO_RE = re.compile(
    r"\b(4k|uhd|fhd|full\s*hd|hd|sd|h\.?\s*265|h\.?\s*264|hevc|avc|"
    r"2160p|1080p|720p|480p|360p|backup|alt|alternativo|ao\s+vivo|live)\b",
    re.IGNORECASE,
)
SUFIXO_OPCAO_RE = re.compile(
    r"\s+(?:opc(?:ao|ão)?|op|link|fonte|srv|servidor)\s*#?\d+\s*$",
    re.IGNORECASE,
)

ADULTO_RE = re.compile(
    r"(?:\b(adulto|adult|xxx|porn|porno|erotico|erótico|playboy|sexy\s*hot|"
    r"sextreme|venus|brazzers|private|penthouse|hustler|for\s*man|man\s*x)\b|\+18|18\+)",
    re.IGNORECASE,
)
RADIO_RE = re.compile(
    r"\b(radio|rádio|web\s*radio|webradio)\b|\b\d{2,3}[.,]\d\s*fm\b|\bfm\b",
    re.IGNORECASE,
)
H24_RE = re.compile(r"\b(24\s*h|24\s*hs|24\s*horas|24/7)\b", re.IGNORECASE)

EXT_AUDIO = (".mp3", ".aac", ".ogg", ".flac", ".wav", ".m4a")
EXT_VOD = (".mp4", ".mkv", ".avi", ".mov", ".wmv")
CLEARKEY_HEX_RE = re.compile(r"^([0-9a-fA-F]{16,64})\s*:\s*([0-9a-fA-F]{16,64})$")


def limpar_texto(texto: str | None) -> str:
    if not texto:
        return ""
    if LIMPAR_EMOJIS:
        texto = EMOJI_RE.sub(" ", texto)
    texto = CTRL_CHARS_RE.sub("", texto)
    texto = re.sub(r"[\r\n\t]+", " ", texto)
    return re.sub(r"\s{2,}", " ", texto).strip()


def normalizar_nome(nome: str) -> str:
    texto = limpar_texto(nome)
    nfkd = unicodedata.normalize("NFKD", texto)
    sem_acento = "".join(c for c in nfkd if not unicodedata.combining(c))
    sem_acento = sem_acento.lower().replace("+", " plus ")
    sem_acento = re.sub(r"[^a-z0-9\s]", " ", sem_acento)
    return re.sub(r"\s+", " ", sem_acento).strip()


def detectar_qualidade(nome: str) -> str:
    t = nome.lower()
    if re.search(r"\b(4k|uhd|2160p)\b", t):
        return "4K"
    if re.search(r"\b(fhd|full\s*hd|1080p)\b", t):
        return "FHD"
    if re.search(r"\b(hd|720p)\b", t):
        return "HD"
    if re.search(r"\b(sd|480p|360p)\b", t):
        return "SD"
    return ""


def limpar_nome_exibicao(nome_bruto: str) -> str:
    nome = limpar_texto(nome_bruto)
    if not nome:
        return ""
    limpo = PREFIXO_PAIS_RE.sub("", nome)
    limpo = TAG_COLCHETE_RUIDO_RE.sub(" ", limpo)
    limpo = TAG_SOLTA_RUIDO_RE.sub(" ", limpo)
    limpo = SUFIXO_OPCAO_RE.sub("", limpo)
    limpo = re.sub(r"^[\s\-:|/·•]+|[\s\-:|/·•]+$", "", limpo)
    limpo = re.sub(r"\s{2,}", " ", limpo).strip()
    return limpo if limpo else nome


def logo_segura(url: str) -> str:
    u = limpar_texto(url)
    if not u or not u.startswith(("http://", "https://")):
        return ""
    low = u.lower()
    if IGNORAR_WEBP and (
        low.endswith(".webp") or "format=webp" in low or ".webp?" in low
    ):
        return ""
    if any(host in low for host in HOSTS_INSTAVEIS):
        return ""
    return u


def b64url_to_hex(valor: str) -> str:
    s = valor.strip()
    if not s:
        return ""
    pad = "=" * (-len(s) % 4)
    try:
        return base64.urlsafe_b64decode(s + pad).hex()
    except (binascii.Error, ValueError):
        return ""


def parse_clearkey(valor: str) -> str:
    v = valor.strip()
    if not v:
        return ""
    m = CLEARKEY_HEX_RE.match(v)
    if m:
        return f"{m.group(1).lower()}:{m.group(2).lower()}"
    if v.startswith("{"):
        try:
            obj = json.loads(v)
            keys = obj.get("keys")
            if isinstance(keys, list) and keys:
                k0 = keys[0]
                kid_hex = b64url_to_hex(str(k0.get("kid", "")))
                k_hex = b64url_to_hex(str(k0.get("k", "")))
                if kid_hex and k_hex:
                    return f"{kid_hex}:{k_hex}"
        except (ValueError, TypeError, KeyError):
            return ""
    return ""


def dividir_url_e_cabecalhos(raw_url: str) -> tuple[str, str, str]:
    url = raw_url.strip()
    agente = ""
    referer = ""
    if "|" in url:
        base, resto = url.split("|", 1)
        if any(
            k in resto.lower() for k in ("user-agent=", "referer=", "referrer=")
        ):
            url = base.strip()
            for parte in resto.split("&"):
                if "=" not in parte:
                    continue
                chave, val = parte.split("=", 1)
                chave_low = chave.strip().lower()
                val_dec = limpar_texto(urllib.parse.unquote(val.strip()))
                if chave_low == "user-agent" and val_dec:
                    agente = val_dec
                elif chave_low in ("referer", "referrer") and val_dec:
                    referer = val_dec
    return url, agente, referer


def classificar_texto(texto: str) -> str:
    t = normalizar_nome(texto)
    if not t:
        return ""
    if ADULTO_RE.search(texto) or ADULTO_RE.search(t):
        return "Adulto"
    if "pluto" in t:
        return "Pluto TV"
    if H24_RE.search(texto) or H24_RE.search(t):
        return "24 Horas"
    if any(k in t for k in ("noticia", "news", "jornal")):
        return "Notícias"
    if any(
        k in t
        for k in (
            "esporte",
            "sport",
            "futebol",
            "soccer",
            "luta",
            "ufc",
            "nba",
            "premiere",
            "combate",
            "espn",
            "dazn",
            "caze",
        )
    ):
        return "Esportes"
    if any(
        k in t
        for k in (
            "infantil",
            "kids",
            "crianca",
            "desenho",
            "animac",
            "cartoon",
            "nick",
            "gloob",
            "disney",
        )
    ):
        return "Infantil"
    if any(
        k in t
        for k in (
            "document",
            "ciencia",
            "historia",
            "natureza",
            "discovery",
            "natgeo",
            "national geographic",
            "animal planet",
            "history",
        )
    ):
        return "Documentários"
    if any(k in t for k in ("music", "clip", "mtv", "bis", "trace", "vevo")):
        return "Músicas"
    if any(
        k in t
        for k in (
            "filme",
            "movie",
            "cinema",
            "cine",
            "serie",
            "novela",
            "telecine",
            "hbo",
            "paramount",
            "universal",
            "warner",
            "sony",
            "axn",
            "tnt",
            "space",
            "megapix",
            "amc",
            "syfy",
            "studio",
            "a e",
        )
    ):
        return "Filmes e Séries"
    if any(
        k in t
        for k in (
            "aberta",
            "aberto",
            "publica",
            "regional",
            "regionais",
            "globo",
            "sbt",
            "record",
            "band",
            "redetv",
            "rede tv",
            "cultura",
        )
    ):
        return "TV Aberta"
    if any(
        k in t
        for k in (
            "variedade",
            "entretenimento",
            "lifestyle",
            "gastronom",
            "culinaria",
            "realit",
            "moda",
            "viagem",
            "gnt",
            "viva",
            "globoplay",
            "multishow",
            "hgtv",
            "food",
            "tlc",
        )
    ):
        return "Variedades"
    return ""


def mapear_categoria(grupo_bruto: str, nome_canal: str) -> str:
    # Adulto no nome tem prioridade mesmo se o grupo vier genérico
    if ADULTO_RE.search(nome_canal):
        return "Adulto"
    cat = classificar_texto(grupo_bruto)
    if cat:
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
