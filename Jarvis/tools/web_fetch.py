"""web_fetch — gorunmez arka plan web okuyucu (deep read).

Tarayici ACMAZ, ekran goruntusu ALMAZ: verilen URL'yi arka planda indirir,
HTML'i temiz Markdown'a cevirir ve sonucu (mevcut Gemini tool dongusu uzerinden)
modele verir. Boylece makale ozetleme, dokumantasyon okuma veya fiyat kontrolu
1-2 saniyede biter; ekran/vision kotasi harcanmaz.

Davranis:
  - Yalnizca http/https desteklenir (file/SSH vb. reddedilir).
  - HTTP GET + yonlendirme takibi; indirme boyutu sinirlidir.
  - script/style/nav/footer/reklam gibi gurultu temizlenir; baslik, paragraf,
    baslik etiketleri, listeler, linkler ve kod bloklari korunur.
  - Icerik turu HTML/XML/metin/JSON degilse anlasilir hata doner.
  - Cikti max_chars ile sinirlanir (varsayilan 12000); tam uzunluk raporlanir.
"""
from __future__ import annotations

import html as html_module
import json
import logging
import re
from urllib.parse import urljoin, urlparse

log = logging.getLogger("jarvis.web_fetch")

DEFAULT_MAX_CHARS = 12000
MAX_DOWNLOAD_BYTES = 3_000_000
REQUEST_TIMEOUT = 18
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

WEB_FETCH_SCHEMA = {
    "name": "web_fetch",
    "description": (
        "Bir web sayfasini tarayici ACMADAN arka planda indirip temiz Markdown "
        "metnine cevirir. Kullanici bir URL verdiginde veya 'su sayfayi oku / "
        "linki ozetle / bu dokumani anlat / fiyati kontrol et' dediginde kullan. "
        "Ekran goruntusu veya tarayici otomasyonu yerine bunu tercih et. "
        "Donen 'markdown' alanindaki icerigi kullanici sorusuna gore ozetle; "
        "ham linkleri oldugu gibi dokme. Sayfa cok uzunsa 'truncated' alanina bak."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "url": {
                "type": "string",
                "description": "Okunacak sayfanin adresi (ornek: https://ornek.com/makale).",
            },
            "soru": {
                "type": "string",
                "description": "Sayfayla ilgili ozel soru (opsiyonel; ornegin 'fiyati nedir').",
            },
            "max_chars": {
                "type": "integer",
                "description": "Donen metnin en fazla karakter sayisi (varsayilan 12000).",
            },
        },
        "required": ["url"],
    },
}


def _clean_url(raw: str) -> str:
    url = (raw or "").strip().strip('"').strip("'")
    if not url:
        return ""
    if url.startswith("//"):
        url = "https:" + url
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", url):
        scheme = url.split("://", 1)[0].lower()
        if scheme not in ("http", "https"):
            return ""
        return url
    return "https://" + url


def _fetch(url: str):
    """URL'yi indirir; (response, text, content_type) doner. Hata -> exception."""
    import requests

    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,"
                  "text/plain;q=0.8,application/json;q=0.7,*/*;q=0.5",
        "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
    }
    resp = requests.get(url, headers=headers, timeout=REQUEST_TIMEOUT,
                        allow_redirects=True)
    content = resp.content[:MAX_DOWNLOAD_BYTES]
    content_type = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
    encoding = resp.encoding
    if not encoding or encoding.lower() in ("iso-8859-1", "latin-1", "ascii"):
        try:
            encoding = resp.apparent_encoding or encoding or "utf-8"
        except Exception:  # noqa: BLE001
            encoding = encoding or "utf-8"
    try:
        text = content.decode(encoding or "utf-8", errors="replace")
    except (LookupError, TypeError):
        text = content.decode("utf-8", errors="replace")
    return resp, text, content_type


def _fallback_text(html: str) -> str:
    """BeautifulSoup yoksa: kabaca etiketleri temizle, duz metin don."""
    html = re.sub(r"(?is)<(script|style|noscript|svg|head)[^>]*>.*?</\1>", " ", html)
    text = re.sub(r"(?is)<br\s*/?>", "\n", html)
    text = re.sub(r"(?is)</(p|div|li|h[1-6]|tr|section|article)>", "\n", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = html_module.unescape(text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _render_node(node, base_url: str) -> str:
    from bs4 import NavigableString, Tag

    if isinstance(node, NavigableString):
        return re.sub(r"[ \t\r\f\v]+", " ", str(node))
    if not isinstance(node, Tag):
        return ""
    name = (node.name or "").lower()
    if name in ("script", "style", "noscript", "svg", "iframe", "canvas",
                "template", "form", "button", "input", "select", "textarea"):
        return ""
    inner = "".join(_render_node(child, base_url) for child in node.children)

    if name in ("h1", "h2", "h3", "h4", "h5", "h6"):
        return f"\n\n{'#' * int(name[1])} {inner.strip()}\n\n"
    if name == "p":
        return f"\n\n{inner.strip()}\n\n"
    if name == "br":
        return "\n"
    if name == "hr":
        return "\n\n---\n\n"
    if name in ("strong", "b"):
        value = inner.strip()
        return f"**{value}**" if value else ""
    if name in ("em", "i"):
        value = inner.strip()
        return f"*{value}*" if value else ""
    if name == "code":
        if node.find_parent("pre") is not None:
            return inner
        value = inner.strip()
        return f"`{value}`" if value else ""
    if name == "pre":
        raw = node.get_text("\n", strip=False).strip()
        return f"\n\n```\n{raw}\n```\n\n"
    if name == "a":
        href = (node.get("href") or "").strip()
        value = inner.strip()
        if not href or href.startswith("#") or href.lower().startswith("javascript:"):
            return value
        if href.lower().startswith(("mailto:", "tel:")):
            return value
        absolute = urljoin(base_url, href) if base_url else href
        return f"[{value or absolute}]({absolute})"
    if name == "img":
        alt = (node.get("alt") or "").strip()
        src = (node.get("src") or "").strip()
        if not src or src.startswith("data:"):
            return ""
        absolute = urljoin(base_url, src) if base_url else src
        return f"![{alt}]({absolute})"
    if name == "li":
        return f"\n- {inner.strip()}"
    if name == "blockquote":
        lines = [line for line in inner.strip().splitlines() if line.strip()]
        return "\n\n" + "\n".join("> " + line for line in lines) + "\n\n"
    if name in ("ul", "ol"):
        return f"\n{inner}\n"
    if name == "tr":
        cells = node.find_all(["td", "th"], recursive=False)
        if cells:
            values = [cell.get_text(" ", strip=True) for cell in cells]
            return "\n| " + " | ".join(values) + " |"
        return "\n" + inner
    if name == "table":
        return f"\n\n{inner.strip()}\n\n"
    if name in ("div", "section", "article", "main", "header", "footer",
                "aside", "nav"):
        return f"\n{inner}\n"
    return inner


def _html_to_markdown(html: str, base_url: str = "") -> tuple[str, str]:
    """(title, markdown) doner. bs4 varsa yapısal, yoksa duz metin."""
    try:
        from bs4 import BeautifulSoup
    except ImportError:
        return "", _fallback_text(html)

    try:
        soup = BeautifulSoup(html, "lxml")
    except Exception:  # noqa: BLE001 — lxml yoksa stdlib parser
        soup = BeautifulSoup(html, "html.parser")

    title_tag = soup.find("title")
    title = title_tag.get_text(" ", strip=True) if title_tag else ""

    for tag in soup(["script", "style", "noscript", "svg", "iframe", "canvas",
                     "template", "form", "button", "input", "select", "textarea"]):
        tag.decompose()

    selectors = (
        ".ad", ".ads", ".advert", ".advertisement", ".ad-container", ".reklam",
        ".cookie", ".cookies", ".cookie-banner", ".newsletter", ".subscribe",
        ".sidebar", ".side-bar", ".related", ".related-posts", ".breadcrumb",
        ".breadcrumbs", ".modal", ".popup", ".share", ".social", ".comments",
    )
    for selector in selectors:
        try:
            for tag in soup.select(selector):
                tag.decompose()
        except Exception:  # noqa: BLE001
            continue

    root = (soup.find("article") or soup.find("main")
            or soup.find(attrs={"role": "main"}) or soup.find(id="content")
            or soup.body or soup)
    text = _render_node(root, base_url)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n[ \t]+\n", "\n\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return title, text.strip()


def web_fetch(url: str, soru: str = "", max_chars: int = DEFAULT_MAX_CHARS) -> dict:
    """Bir URL'yi arka planda okuyup temiz Markdown olarak doner."""
    clean = _clean_url(url)
    if not clean:
        return {
            "success": False,
            "error": ("Gecerli bir http/https URL'si ver. Ornek: "
                      "https://ornek.com/makale"),
        }
    parsed = urlparse(clean)
    if not parsed.netloc:
        return {"success": False, "error": f"URL gecersiz gorunuyor: {url}"}

    try:
        max_chars = max(1000, min(int(max_chars or DEFAULT_MAX_CHARS), 30000))
    except (TypeError, ValueError):
        max_chars = DEFAULT_MAX_CHARS

    try:
        resp, text, content_type = _fetch(clean)
    except Exception as exc:  # noqa: BLE001
        log.warning("web_fetch indirilemedi (%s): %s", clean, exc)
        return {"success": False, "url": clean,
                "error": f"Sayfa indirilemedi: {exc}"}

    status = int(getattr(resp, "status_code", 0) or 0)
    final_url = str(getattr(resp, "url", clean) or clean)
    if status >= 400:
        return {
            "success": False,
            "url": final_url,
            "status": status,
            "error": f"Sunucu {status} dondurdu; sayfa okunamadi.",
        }

    readable = (
        content_type in ("", "text/html", "application/xhtml+xml", "text/plain",
                         "application/xml", "text/xml", "application/json")
        or "html" in content_type or content_type.startswith("text/")
    )
    if not readable:
        return {
            "success": False,
            "url": final_url,
            "status": status,
            "content_type": content_type,
            "error": (f"Bu icerik turu okunamaz ({content_type or 'bilinmiyor'}). "
                      "Bu arac HTML/metin sayfalar icindir; PDF/gorsel icin "
                      "Telegram'a dosya gonder."),
        }

    if content_type == "application/json":
        try:
            payload = json.loads(text)
            markdown = json.dumps(payload, ensure_ascii=False, indent=2)
            title = ""
        except (ValueError, TypeError):
            markdown, title = text, ""
    elif "html" in content_type or content_type in ("", "application/xhtml+xml"):
        title, markdown = _html_to_markdown(text, final_url)
    else:
        title, markdown = "", text

    if not markdown.strip():
        return {"success": False, "url": final_url, "status": status,
                "error": "Sayfada okunabilir metin bulunamadi."}

    full_len = len(markdown)
    truncated = full_len > max_chars
    result = {
        "success": True,
        "url": final_url,
        "status": status,
        "content_type": content_type or "text/html",
        "title": title,
        "chars": full_len,
        "truncated": truncated,
        "markdown": markdown[:max_chars],
        "message": ("Sayfa okundu. Icerigi kullanici sorusuna gore ozetle."
                    if not truncated else
                    "Sayfa okundu (cok uzun, kirpildi). Icerigi ozetle."),
    }
    if (soru or "").strip():
        result["soru"] = soru.strip()
    log.info("web_fetch: %s (%d karakter, %s)", final_url, full_len,
             "kirpildi" if truncated else "tam")
    return result
