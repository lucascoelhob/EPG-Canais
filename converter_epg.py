import json
import re
import time
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

XML_FILE = Path("epg-main-lite.xml")
# Se quiser ignorar o XML local e baixar sempre da internet, cole o link abaixo:
EPG_URL = "https://vinnyoliveira.github.io/epg-br/epg-lite.xml"
EPG_FALLBACK_URL = "https://vinnyoliveira.github.io/epg-br/epg-lite.xml"

OUT_DIR = Path("canais")
OUT_DIR.mkdir(exist_ok=True)
EPG_FILE = OUT_DIR / "epg.json"
EPG_LEVE_FILE = OUT_DIR / "epg-leve.json"
GUIA_FILE = OUT_DIR / "guia.txt"

TS_RE = re.compile(r"^(\d{12,14})(?:\s*([+-]\d{2}):?(\d{2}))?")
QUAL_RE = re.compile(r"[\[\(]?\b(4K|UHD|FHD|FULL\s*HD|HD|SD)\b[\]\)]?", re.IGNORECASE)

JANELA_PASSADO = 6 * 3600       # mantém programas que terminaram até 6h atrás
JANELA_FUTURO = 7 * 86400       # mantém programas que começam até 7 dias à frente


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


def baixar_bytes(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read()


def carregar_xml_bytes() -> tuple[bytes, str]:
    if EPG_URL.strip():
        return baixar_bytes(EPG_URL.strip()), EPG_URL.strip()

    if XML_FILE.exists():
        return XML_FILE.read_bytes(), str(XML_FILE)

    xmls = sorted(Path(".").glob("*.xml"))
    if xmls:
        return xmls[0].read_bytes(), str(xmls[0])

    return baixar_bytes(EPG_FALLBACK_URL), EPG_FALLBACK_URL


def parse_xmltv_time(texto: str):
    if not texto:
        return None
    m = TS_RE.match(texto.strip())
    if not m:
        return None
    digits = m.group(1).ljust(14, "0")
    try:
        dt_naive = datetime.strptime(digits, "%Y%m%d%H%M%S")
    except ValueError:
        return None

    if m.group(2) and m.group(3):
        sinal = -1 if m.group(2).startswith("-") else 1
        horas = int(m.group(2)[1:])
        minutos = int(m.group(3))
        tz = timezone(timedelta(hours=sinal * horas, minutes=sinal * minutos))
    else:
        tz = timezone.utc

    return int(dt_naive.replace(tzinfo=tz).timestamp())


def limpar_grade(lista):
    lista.sort(key=lambda x: (x[0], x[1]))
    resultado = []
    for ini, fim, tit in lista:
        if not tit or fim <= ini:
            continue
        if (
            resultado
            and resultado[-1][0] == ini
            and resultado[-1][1] == fim
            and resultado[-1][2] == tit
        ):
            continue
        while resultado and resultado[-1][1] > ini:
            if resultado[-1][0] < ini:
                resultado[-1][1] = ini
                break
            resultado.pop()
        resultado.append([ini, fim, tit])
    return resultado


xml_bytes, origem = carregar_xml_bytes()
root = ET.fromstring(xml_bytes)

display_names = {}
for ch in root.findall("channel"):
    cid = normalizar_id(ch.attrib.get("id", ""))
    if not cid:
        continue
    nomes = []
    for dn in ch.findall("display-name"):
        texto = " ".join((dn.text or "").split())
        if texto and texto not in nomes:
            nomes.append(texto)
    if nomes:
        display_names[cid] = nomes

agora = int(time.time())
limite_inf = agora - JANELA_PASSADO
limite_sup = agora + JANELA_FUTURO

programas_brutos = {}
programas_janela = {}

for prog in root.findall("programme"):
    cid = normalizar_id(prog.attrib.get("channel", ""))
    if not cid:
        continue
    ini = parse_xmltv_time(prog.attrib.get("start", ""))
    fim = parse_xmltv_time(prog.attrib.get("stop", ""))
    if ini is None or fim is None or fim <= ini:
        continue

    titulo_el = prog.find("title")
    titulo = " ".join((titulo_el.text or "").split()) if titulo_el is not None else ""
    if not titulo:
        continue

    programas_brutos.setdefault(cid, []).append([ini, fim, titulo])
    if fim > limite_inf and ini < limite_sup:
        programas_janela.setdefault(cid, []).append([ini, fim, titulo])

if programas_janela:
    fonte_programas = programas_janela
    aviso = ""
else:
    fonte_programas = programas_brutos
    aviso = " (AVISO: nenhum programa na janela atual; XML pode estar vencido)"

grade = {}
total_programas = 0
for cid in sorted(fonte_programas.keys()):
    limpa = limpar_grade(fonte_programas[cid])
    if limpa:
        grade[cid] = limpa
        total_programas += len(limpa)

if not grade:
    raise SystemExit(f"Nenhum programa válido encontrado em {origem}.")

payload = {
    "v": 1,
    "gerado": agora,
    "g": grade,
    "m": {},
}
conteudo_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"

# Mantém o formato enxuto obrigatório [inicio_utc, fim_utc, titulo] em ambos
EPG_FILE.write_text(conteudo_json, encoding="utf-8", newline="\n")
EPG_LEVE_FILE.write_text(conteudo_json, encoding="utf-8", newline="\n")

# Gera guia.txt para casar nomes da lista M3U8 com as chaves de epg.json
guia_map = {}
for cid in sorted(grade.keys()):
    for raw_name in display_names.get(cid, []):
        norm = normalizar(raw_name)
        if norm:
            guia_map.setdefault(norm, cid)

for cid in sorted(grade.keys()):
    for raw_name in display_names.get(cid, []):
        norm_limpo = normalizar(QUAL_RE.sub(" ", raw_name))
        if norm_limpo:
            guia_map.setdefault(norm_limpo, cid)

for cid in sorted(grade.keys()):
    base_id = normalizar(cid.split(".", 1)[0])
    if base_id:
        guia_map.setdefault(base_id, cid)

linhas_guia = [f"guiadetv\t{chave}\t{cid}" for chave, cid in sorted(guia_map.items())]
GUIA_FILE.write_text("\n".join(linhas_guia) + "\n", encoding="utf-8", newline="\n")

print(
    f"OK! Origem: {origem} | Canais com EPG: {len(grade)} | "
    f"Programas: {total_programas} | Entradas no guia.txt: {len(linhas_guia)}{aviso}"
)
