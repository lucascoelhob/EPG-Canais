import gzip
import io
import re
import sys
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter

# ================= CONFIGURAÇÃO =================
EPG_URL = "https://vinnyoliveira.github.io/epg-br/epg.xml"
OUTPUT_M3U = "lista.m3u"

M3U_SOURCES = [
    "https://raw.githubusercontent.com/Ramys/Iptv-Brasil-2027/refs/heads/master/S%C3%B3-Canais%20(2).m3u8",
    "http://m3u4u.com/m3u/w16vy57gvdc922e4y39p",
]

# False = remove só URLs repetidas (mantém canais reserva/backup).
# True = deixa apenas 1 entrada por nome de canal.
DEDUP_BY_NAME = False
# ================================================

TAG_NOISE_RE = re.compile(
    r"\b(fhd|uhd|4k|hd|sd|hevc|h\.?265|h\.?264|ao\s*vivo|live|24h)\b",
    re.IGNORECASE,
)
ATTR_RE = re.compile(r'([a-zA-Z0-9_-]+)="([^"]*)"')


def normalize_compact(text: str) -> str:
    if not text:
        return ""
    text = text.strip().lower()
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"\.br$", "", text)
    text = re.sub(r"\[[^\]]*\]", " ", text)
    text = text.replace("+", "plus")
    text = TAG_NOISE_RE.sub(" ", text)
    text = re.sub(r"[^a-z0-9]+", "", text)
    return text


def fetch_bytes(url: str, timeout: int = 60) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; IPTV-Merger/1.0)",
            "Accept": "*/*",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read()
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    return data


def decode_text(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("latin-1", errors="replace")


def load_epg(xml_bytes: bytes):
    id_lower_map = {}
    logos = {}
    raw_aliases = []
    prog_counts = Counter()

    try:
        context = ET.iterparse(io.BytesIO(xml_bytes), events=("end",))
        for _, elem in context:
            if elem.tag == "channel":
                cid = (elem.get("id") or "").strip()
                if cid:
                    id_lower_map[cid.lower()] = cid

                    icon = elem.find("icon")
                    if icon is not None and icon.get("src"):
                        logos[cid] = icon.get("src").strip()

                    raw_aliases.append((cid, cid))
                    for dn in elem.findall("display-name"):
                        if dn.text and dn.text.strip():
                            raw_aliases.append((dn.text.strip(), cid))
                elem.clear()
            elif elem.tag == "programme":
                cid = (elem.get("channel") or "").strip()
                if cid:
                    prog_counts[cid] += 1
                elem.clear()
    except ET.ParseError as e:
        print(f"ERRO: EPG baixado está inválido ou malformado: {e}")
        sys.exit(1)

    alias_map = {}
    for alias, cid in raw_aliases:
        key = normalize_compact(alias)
        if not key:
            continue
        if key not in alias_map:
            alias_map[key] = cid
        elif prog_counts[cid] > prog_counts[alias_map[key]]:
            alias_map[key] = cid

    print(
        f"EPG OK: {len(id_lower_map)} canais, {len(logos)} logos, "
        f"{sum(prog_counts.values())} programas."
    )
    return id_lower_map, alias_map, logos


def match_channel(attrs: dict, display_name: str, id_lower_map: dict, alias_map: dict) -> str:
    raw_id = attrs.get("tvg-id", "").strip()
    if raw_id and raw_id.lower() in id_lower_map:
        return id_lower_map[raw_id.lower()]

    candidates = [raw_id, attrs.get("tvg-name", ""), display_name]
    for cand in candidates:
        key = normalize_compact(cand)
        if key and key in alias_map:
            return alias_map[key]

    for cand in candidates:
        key = normalize_compact(cand)
        for suffix in ("brasil", "brazil", "tv"):
            if key.endswith(suffix) and len(key) - len(suffix) > 2:
                short_key = key[: -len(suffix)]
                if short_key in alias_map:
                    return alias_map[short_key]

    return raw_id


def split_extinf(line: str):
    in_quotes = False
    comma_idx = -1
    for i, ch in enumerate(line):
        if ch == '"':
            in_quotes = not in_quotes
        elif ch == "," and not in_quotes:
            comma_idx = i
            break
    if comma_idx == -1:
        return {}, ""
    header = line[:comma_idx]
    name = line[comma_idx + 1 :].strip()
    attrs = {k.lower(): v.strip() for k, v in ATTR_RE.findall(header)}
    return attrs, name


def parse_m3u(content: str):
    entries = []
    pending_extinf = None
    extra_lines = []

    for raw in content.splitlines():
        line = raw.strip()
        if not line or line.startswith("#EXTM3U"):
            continue
        if line.startswith("#EXTINF:"):
            pending_extinf = line
            extra_lines = []
        elif line.startswith("#"):
            if pending_extinf:
                extra_lines.append(line)
        else:
            if pending_extinf and line.startswith(("http://", "https://", "rtmp://", "rtsp://")):
                entries.append((pending_extinf, extra_lines, line))
            pending_extinf = None
            extra_lines = []

    return entries


def build_extinf(extinf_line: str, tvg_id: str, tvg_name: str, tvg_logo: str, group_title: str, display_name: str) -> str:
    m = re.match(r"(#EXTINF:\s*-?\d+)", extinf_line)
    prefix = m.group(1) if m else "#EXTINF:-1"

    attrs = []
    if tvg_id:
        attrs.append(f'tvg-id="{tvg_id}"')
    if tvg_name:
        attrs.append(f'tvg-name="{tvg_name.replace(chr(34), chr(39))}"')
    if tvg_logo:
        attrs.append(f'tvg-logo="{tvg_logo}"')
    if group_title:
        attrs.append(f'group-title="{group_title.replace(chr(34), chr(39))}"')

    attr_str = " ".join(attrs)
    return f"{prefix} {attr_str},{display_name}" if attr_str else f"{prefix},{display_name}"


def main():
    try:
        print(f"Baixando EPG: {EPG_URL}")
        epg_bytes = fetch_bytes(EPG_URL, timeout=60)
    except Exception as e:
        print(f"ERRO ao baixar EPG ({e}). Abortando para manter a lista atual.")
        sys.exit(1)

    id_lower_map, alias_map, logos = load_epg(epg_bytes)

    seen_urls = set()
    seen_names = set()
    out_lines = [f'#EXTM3U url-tvg="{EPG_URL}" x-tvg-url="{EPG_URL}"']
    total = 0
    matched = 0

    for url in M3U_SOURCES:
        try:
            print(f"Baixando: {url}")
            content = decode_text(fetch_bytes(url, timeout=30))
            entries = parse_m3u(content)
            print(f"  -> {len(entries)} entradas lidas")
        except Exception as e:
            print(f"  -> AVISO: falha ao baixar fonte ({e}), pulando.")
            continue

        for extinf_line, extras, stream_url in entries:
            if stream_url in seen_urls:
                continue

            attrs, display_name = split_extinf(extinf_line)
            name_key = normalize_compact(display_name or attrs.get("tvg-name", ""))
            if DEDUP_BY_NAME and name_key and name_key in seen_names:
                continue

            seen_urls.add(stream_url)
            if name_key:
                seen_names.add(name_key)

            tvg_id = match_channel(attrs, display_name, id_lower_map, alias_map)
            if tvg_id in logos or tvg_id.lower() in id_lower_map:
                matched += 1

            tvg_name = attrs.get("tvg-name") or display_name
            tvg_logo = logos.get(tvg_id) or attrs.get("tvg-logo", "")
            group_title = attrs.get("group-title", "Geral")

            out_lines.append(
                build_extinf(extinf_line, tvg_id, tvg_name, tvg_logo, group_title, display_name)
            )
            out_lines.extend(extras)
            out_lines.append(stream_url)
            total += 1

    if total == 0:
        print("ERRO: nenhum canal carregado das fontes M3U. Abortando para não apagar a lista atual.")
        sys.exit(1)

    with open(OUTPUT_M3U, "w", encoding="utf-8") as f:
        f.write("\n".join(out_lines) + "\n")

    print(f"Pronto: {OUTPUT_M3U} gerado com {total} canais ({matched} vinculados ao EPG).")


if __name__ == "__main__":
    main()
