"""
API pessoal de animes (FastAPI + Consumet + Anivault) e site FunAnim.

Uso:
    pip install -r requirements.txt
    uvicorn main:app --host 0.0.0.0 --port 8000

O site fica em http://localhost:8000/ (pasta web/) e usa esta mesma API.

Variáveis de ambiente:
    CONSUMET_BASES     bases Consumet separadas por vírgula (vazio desliga o Consumet)
    CONSUMET_MOUNTS    provedores Consumet separados por vírgula (ordem = prioridade)
    ANIVAULT_URL       endereço da Anivault-API (padrão: http://127.0.0.1:3000)
    ANIVAULT_SOURCES   fontes da Anivault separadas por vírgula (padrão: megaplay,anikoto)
    PORT               porta do servidor (padrão: 8000)
"""
import asyncio
import difflib
import html
import logging
import os
import re
import threading
import time
import unicodedata
from contextlib import asynccontextmanager
from dataclasses import dataclass, asdict, field
from datetime import datetime
from pathlib import Path as FilePath
from typing import Optional, List, Dict, Any
from urllib.parse import quote, urljoin, urlparse

import aiohttp
from fastapi import FastAPI, HTTPException, Path, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import uvicorn

# ==================== CONFIGURAÇÃO E LOGGING ====================
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger('anime_scraper')

ANILIST_URL = "https://graphql.anilist.co"


# ==================== HELPERS ====================
def norm_title(text: Optional[str]) -> str:
    """Normaliza um título para comparação (sem acento, minúsculo, só letras/números)."""
    text = unicodedata.normalize("NFKD", text or "")
    text = text.encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def is_fresh(when: Optional[datetime], max_age_seconds: float) -> bool:
    """True se 'when' existe e tem menos de 'max_age_seconds' segundos."""
    if when is None:
        return False
    return (datetime.now() - when).total_seconds() < max_age_seconds


# ==================== MODELOS DE DADOS ====================
@dataclass
class AnimeInfo:
    id: str
    title: str
    title_japanese: Optional[str] = None
    title_english: Optional[str] = None
    synopsis: Optional[str] = None
    image_url: Optional[str] = None
    type: str = "TV"  # TV, Movie, OVA, ONA, Special, Music
    episodes: Optional[int] = None
    status: str = "Unknown"  # Finished, Airing, Not yet aired
    genres: List[str] = field(default_factory=list)
    rating: Optional[float] = None
    year: Optional[int] = None
    season: Optional[str] = None
    studios: List[str] = field(default_factory=list)
    sources: List[str] = field(default_factory=list)
    trailer_url: Optional[str] = None
    popularity_rank: Optional[int] = None
    score: Optional[float] = None
    scored_by: Optional[int] = None
    favorites: Optional[int] = None
    members: Optional[int] = None
    external_ids: Dict[str, Any] = field(default_factory=dict)
    last_updated: Optional[datetime] = None
    source_metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        if self.last_updated:
            data['last_updated'] = self.last_updated.isoformat()
        return data


@dataclass
class StreamSource:
    site_name: str
    url: str
    available: bool = True
    is_m3u8: bool = False
    quality: List[str] = field(default_factory=list)
    servers: List[str] = field(default_factory=list)
    last_checked: Optional[datetime] = None
    response_time_ms: Optional[float] = None
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        if self.last_checked:
            data['last_checked'] = self.last_checked.isoformat()
        return data


@dataclass
class AnimeEpisodeStreaming:
    anime_id: str
    episode_number: int
    streams: List[StreamSource] = field(default_factory=list)
    fallback_streams: List[StreamSource] = field(default_factory=list)
    primary_stream: Optional[StreamSource] = None
    all_sources_available: bool = True
    last_scraped: Optional[datetime] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            'anime_id': self.anime_id,
            'episode_number': self.episode_number,
            'streams': [s.to_dict() for s in self.streams],
            'fallback_streams': [s.to_dict() for s in self.fallback_streams],
            'primary_stream': self.primary_stream.to_dict() if self.primary_stream else None,
            'all_sources_available': self.all_sources_available,
            'last_scraped': self.last_scraped.isoformat() if self.last_scraped else None
        }


# ==================== INTERFACE BASE PARA PROVEDORES ====================
class BaseProvider:
    """Classe base para provedores de dados/streams."""

    kind = "generic"
    priority = 0
    needs_probe = True
    BASE_COOLDOWN = 300

    def __init__(self, name: str, base_url: str, delay_range: tuple = (0.5, 1.0)):
        self.name = name
        self.base_url = base_url.rstrip('/')
        self.delay_range = delay_range
        self.session: Optional[aiohttp.ClientSession] = None
        self.is_healthy = True
        self.last_error: Optional[str] = None
        self.last_status: Optional[int] = None
        self._transport_error = False
        self.consecutive_failures = 0
        self.headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'application/json,text/html;q=0.9,*/*;q=0.8',
            'Accept-Language': 'pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7',
        }

    async def initialize(self):
        """Cria a sessão HTTP."""
        if self.session is None or self.session.closed:
            self.session = aiohttp.ClientSession(
                headers=self.headers,
                timeout=aiohttp.ClientTimeout(total=20)
            )

    async def close(self):
        """Fecha a sessão HTTP."""
        if self.session and not self.session.closed:
            await self.session.close()

    async def _json(self, url: str, **kw) -> Optional[Any]:
        """GET que devolve JSON, ou None em qualquer falha."""
        await self.initialize()
        if self.delay_range:
            await asyncio.sleep(0.1)
        self.last_status = None
        self._transport_error = False
        try:
            async with self.session.get(url, **kw) as resp:
                self.last_status = resp.status
                if resp.status != 200:
                    self.last_error = f"HTTP {resp.status}: {url}"
                    return None
                try:
                    data = await resp.json(content_type=None)
                except Exception as e:
                    self._transport_error = True
                    self.last_error = f"JSON inválido em {url}: {e}"
                    return None
                self.consecutive_failures = 0
                return data
        except Exception as e:
            self._transport_error = True
            self.consecutive_failures += 1
            self.last_error = str(e)
            return None

    async def probe(self) -> bool:
        """Verifica se o provedor responde."""
        return True


# ==================== PROVEDOR CONSUMET ====================
DEFAULT_CONSUMET = [
    "http://127.0.0.1:3000",              # self-host: primeiro e mais confiável
    "https://api.consumet.org",
    "https://consumet-api.vercel.app",
]
DEFAULT_MOUNTS = ("animekai", "zoro", "gogoanime", "animepahe")
# Rotas de catálogo/recentes de cada mount Consumet (todas devolvem animes legendados).
CONSUMET_LIST_PATHS = {
    "animekai": ("new-releases", "latest-completed", "recent-added", "tv"),
    "zoro": ("top-airing", "most-popular", "latest-completed", "recent-added", "tv"),
    "gogoanime": ("top-airing", "popular", "recent-episodes", "anime-list"),
}
DEFAULT_CONSUMET_LIST_PATHS = (
    "new-releases", "top-airing", "most-popular", "popular",
    "latest-completed", "recent-added",
)

# Consulta usada só como fallback: descobre títulos alternativos (romaji, japonês, sinônimos)
# quando o Consumet não acha nada pelo termo digitado.
ANILIST_SEARCH_QUERY = """
query ($search: String) {
  Page(perPage: 1) {
    media(search: $search, type: ANIME) {
      title { romaji english native }
      synonyms
    }
  }
}
"""


class ConsumetProvider(BaseProvider):
    kind = "stream"
    priority = 10
    needs_probe = False
    BASE_COOLDOWN = 60

    def __init__(self, bases: List[str]):
        bases = [b.rstrip("/") for b in bases if b.strip()]
        super().__init__("Consumet", bases[0] if bases else ANILIST_URL, delay_range=(0.2, 0.6))
        self.bases = bases
        self.mounts = [
            m.strip() for m in os.getenv("CONSUMET_MOUNTS", ",".join(DEFAULT_MOUNTS)).split(",") if m.strip()
        ]
        self._dead_until: Dict[str, float] = {}
        self._resolved: Dict[str, tuple] = {}
        self._anilist_cache: Dict[str, tuple] = {}
        self.last_search_report: Dict[str, Any] = {}
        self.last_fetch_errors: List[str] = []

    async def probe(self) -> bool:
        if not self.bases or not self.mounts:
            self.is_healthy = False
            return False
        ok = bool(await self._fetch(f"/anime/{self.mounts[0]}/naruto"))
        self.is_healthy = ok
        return ok

    def _live_bases(self) -> List[str]:
        now = time.time()
        return [b for b in self.bases if self._dead_until.get(b, 0) < now]

    async def _fetch(self, path: str, **kw) -> Optional[Any]:
        errors: List[str] = []
        for base in self._live_bases():
            data = await self._json(base + path, **kw)
            if data is not None:
                self._dead_until.pop(base, None)
                self.last_fetch_errors = []
                return data
            # A mensagem sempre começa pela base, para o relatório mostrar qual falhou.
            errors.append(f"{base}: {self.last_error or 'sem resposta'}")
            # 4xx (ex.: título não encontrado) não derruba a base; erro de rede, 5xx e
            # 451 (bloqueio do provedor) derrubam.
            status = self.last_status or 0
            if self._transport_error or status >= 500 or status == 451:
                self._dead_until[base] = time.time() + self.BASE_COOLDOWN
                logger.warning("Consumet: base %s em cooldown (%s)", base, path)
        if not errors and not self._live_bases():
            errors.append("todas as bases Consumet em cooldown: " + ", ".join(self.bases))
        self.last_fetch_errors = errors
        return None

    def _candidates(self, anime: AnimeInfo) -> List[str]:
        cands: List[str] = []
        mal = (anime.external_ids or {}).get("mal")
        if mal:
            cands.append(str(mal))                 # mais preciso: id externo
        for t in (anime.title_english, anime.title, anime.title_japanese):
            if t:
                cands.append(t)
        return cands

    @staticmethod
    def _ratio(a: str, b: str) -> float:
        return difflib.SequenceMatcher(None, norm_title(a), norm_title(b)).ratio()

    async def _resolve(self, anime: AnimeInfo) -> Optional[tuple]:
        hit = self._resolved.get(anime.id)
        if hit and is_fresh(hit[0], 3600):
            return hit[1]
        refs = [t for t in (anime.title_english, anime.title) if t]
        if not refs:
            return None
        for mount in self.mounts:
            for cand in self._candidates(anime):
                data = await self._fetch(f"/anime/{mount}/{quote(cand)}")
                if not isinstance(data, dict):
                    continue
                if data.get("episodes"):
                    self._resolved[anime.id] = (datetime.now(), (mount, data))
                    self.is_healthy = True
                    return (mount, data)
                results = data.get("results") or data.get("data") or []
                best, best_ratio = None, 0.0
                for r in results:
                    if not isinstance(r, dict):
                        continue
                    ratio = max(self._ratio(refs[0], r.get("title", "")), *(
                        self._ratio(x, r.get("title", "")) for x in refs[1:] or refs[:1]
                    ))
                    if ratio > best_ratio:
                        best, best_ratio = r, ratio
                if best and best_ratio >= 0.55:
                    info = await self._fetch(f"/anime/{mount}/{quote(str(best.get('id', '')), safe='')}")
                    if isinstance(info, dict) and info.get("episodes"):
                        self._resolved[anime.id] = (datetime.now(), (mount, info))
                        self.is_healthy = True
                        return (mount, info)
        return None

    @staticmethod
    def _pick_episode(episodes: List[Dict[str, Any]], number: int) -> Optional[Dict[str, Any]]:
        for ep in episodes:
            try:
                if float(ep.get("number")) == float(number):
                    return ep
            except (TypeError, ValueError):
                if str(ep.get("number")) == str(number):
                    return ep
        return episodes[number - 1] if 0 < number <= len(episodes) else None

    # ---------- Normalização de dados do Consumet ----------
    @staticmethod
    def _text(value: Any) -> Optional[str]:
        """Aceita string ou dict de títulos ({romaji, english, ...}) e devolve texto."""
        if isinstance(value, str):
            return value.strip() or None
        if isinstance(value, dict):
            for key in ("english", "romaji", "userPreferred", "en", "jp", "native"):
                v = value.get(key)
                if isinstance(v, str) and v.strip():
                    return v.strip()
            for v in value.values():
                if isinstance(v, str) and v.strip():
                    return v.strip()
        return None

    @staticmethod
    def _image(item: Dict[str, Any]) -> Optional[str]:
        img = item.get("image") or item.get("cover") or item.get("poster") or item.get("thumbnail")
        if isinstance(img, dict):
            img = img.get("large") or img.get("medium") or img.get("default") or img.get("url")
        return img if isinstance(img, str) and img.strip() else None

    @staticmethod
    def _items(data: Any) -> List[Dict[str, Any]]:
        """Extrai a lista de resultados de uma resposta de busca do Consumet."""
        if isinstance(data, list):
            return [x for x in data if isinstance(x, dict)]
        if isinstance(data, dict):
            for key in ("results", "data", "animes", "search"):
                val = data.get(key)
                if isinstance(val, list):
                    return [x for x in val if isinstance(x, dict)]
            if data.get("id") and (data.get("title") or data.get("episodes")):
                return [data]
        return []

    def _to_anime(self, mount: str, item: Dict[str, Any]) -> Optional[AnimeInfo]:
        cid = item.get("id")
        title = self._text(item.get("title"))
        if cid is None or not title:
            return None

        genres: List[str] = []
        for g in item.get("genres") or []:
            if isinstance(g, dict):
                g = g.get("name") or g.get("title")
            if g:
                genres.append(str(g))

        eps = item.get("episodes")
        if eps is None:
            eps = item.get("totalEpisodes")
        if isinstance(eps, list):
            episodes = len(eps)
        else:
            try:
                episodes = int(eps) if eps is not None and str(eps).strip() != "" else None
            except (TypeError, ValueError):
                episodes = None

        year = item.get("year") or item.get("releaseDate")
        if isinstance(year, str):
            m = re.search(r"\d{4}", year)
            year = int(m.group(0)) if m else None
        elif isinstance(year, bool) or not isinstance(year, int):
            year = None

        rating = item.get("rating")
        if isinstance(rating, dict):
            rating = rating.get("value") or rating.get("score")
        try:
            rating = float(rating) if rating is not None and str(rating).strip() not in ("", "--", "N/A") else None
        except (TypeError, ValueError):
            rating = None

        synopsis = item.get("description") or item.get("synopsis")
        if isinstance(synopsis, str):
            synopsis = re.sub(r"<[^>]+>", " ", synopsis).strip() or None
        else:
            synopsis = None

        external_ids: Dict[str, Any] = {}
        mal = item.get("malId") or item.get("mal_id") or item.get("mal")
        if mal:
            external_ids["mal"] = str(mal)
        al = item.get("anilistId") or item.get("alId")
        if al:
            external_ids["anilist"] = str(al)

        raw_title = item.get("title")
        title_english = self._text(item.get("titleEnglish"))
        if not title_english and isinstance(raw_title, dict):
            title_english = self._text(raw_title.get("english"))

        return AnimeInfo(
            id=f"{mount}:{cid}",
            title=title,
            title_english=title_english,
            title_japanese=self._text(item.get("titleJapanese")) or (
                self._text(raw_title.get("native") or raw_title.get("jp")) if isinstance(raw_title, dict) else None
            ),
            synopsis=synopsis,
            image_url=self._image(item),
            type=self._text(item.get("type")) or "TV",
            episodes=episodes,
            status=self._text(item.get("status")) or "Unknown",
            genres=genres,
            rating=rating,
            year=year,
            external_ids=external_ids,
            source_metadata={
                "site": f"{self.name}:{mount}",
                "mount": mount,
                "consumet_id": str(cid),
                "url": item.get("url"),
            },
        )

    async def _anilist_titles(self, query: str) -> List[str]:
        """Títulos alternativos do anime (AniList), para tentar a busca de novo no Consumet."""
        hit = self._anilist_cache.get(query)
        if hit and is_fresh(hit[0], 3600):
            return hit[1]
        await self.initialize()
        titles: List[str] = []
        try:
            async with self.session.post(
                ANILIST_URL,
                json={"query": ANILIST_SEARCH_QUERY, "variables": {"search": query}},
            ) as resp:
                if resp.status == 200:
                    payload = await resp.json(content_type=None)
                    page = ((payload or {}).get("data") or {}).get("Page") or {}
                    for media in page.get("media") or []:
                        t = media.get("title") or {}
                        for v in [t.get("english"), t.get("romaji"), t.get("native"), *(media.get("synonyms") or [])]:
                            if isinstance(v, str) and v.strip():
                                titles.append(v.strip())
                else:
                    logger.warning("AniList: HTTP %s para %r", resp.status, query)
        except Exception as e:
            logger.warning("AniList falhou para %r: %s", query, e)
        seen = {norm_title(query)}
        unique: List[str] = []
        for t in titles:
            key = norm_title(t)
            if key and key not in seen:
                seen.add(key)
                unique.append(t)
        unique = unique[:5]
        self._anilist_cache[query] = (datetime.now(), unique)
        return unique

    # ---------- Busca e detalhes (usados pela API) ----------
    async def search(self, query: str, limit: int = 20) -> List[AnimeInfo]:
        """Busca em todos os mounts, sem duplicar pelo título normalizado.

        Se nada for achado, tenta de novo com títulos alternativos vindos do AniList.
        O relatório de cada mount fica em last_search_report.
        """
        found: Dict[str, AnimeInfo] = {}
        report: Dict[str, Any] = {}
        self.last_search_report = report

        async def scan(term: str) -> None:
            for mount in self.mounts:
                if len(found) >= limit:
                    return
                data = await self._fetch(f"/anime/{mount}/{quote(term)}")
                entry = report.setdefault(mount, {"results": 0, "errors": []})
                for item in self._items(data):
                    anime = self._to_anime(mount, item)
                    if anime and norm_title(anime.title) not in found:
                        found[norm_title(anime.title)] = anime
                        entry["results"] += 1
                if data is None:
                    # Guarda uma mensagem por base, sem repetir a cada termo alternativo.
                    visiveis = {e.split(": ", 1)[0] for e in entry["errors"]}
                    for err in self.last_fetch_errors or [self.last_error or "falha ao consultar"]:
                        if err.split(": ", 1)[0] not in visiveis:
                            visiveis.add(err.split(": ", 1)[0])
                            entry["errors"].append(err)

        await scan(query)
        if not found:
            for alt in await self._anilist_titles(query):
                if found:
                    break
                await scan(alt)
        return list(found.values())[:limit]

    async def get_anime(self, anime_key: str) -> Optional[AnimeInfo]:
        """Detalhes de um anime com id no formato 'mount:consumet_id'."""
        mount, sep, cid = anime_key.partition(":")
        if not sep or not cid or mount not in self.mounts:
            return None
        data = await self._fetch(f"/anime/{mount}/{quote(cid, safe='')}")
        if not isinstance(data, dict):
            return None
        return self._to_anime(mount, data)

    async def list_animes(self, limit_per_mount: int = 30) -> List[AnimeInfo]:
        """Lista animes legendados do catálogo de cada mount do Consumet."""
        if not self.bases or not self.mounts:
            return []

        async def one(mount: str) -> List[AnimeInfo]:
            paths = CONSUMET_LIST_PATHS.get(mount, DEFAULT_CONSUMET_LIST_PATHS)
            for path in paths:
                data = await self._fetch(f"/anime/{mount}/{path}", params={"page": 1})
                if data is None:
                    continue
                out: List[AnimeInfo] = []
                for item in self._items(data):
                    anime = self._to_anime(mount, item)
                    if not anime:
                        continue
                    anime.source_metadata = {**(anime.source_metadata or {}), "audio": "Legendado"}
                    anime.last_updated = datetime.now()
                    anime_cache[anime.id] = anime
                    out.append(anime)
                    if len(out) >= limit_per_mount:
                        break
                if out:
                    return out
            return []

        parts = await asyncio.gather(*(one(m) for m in self.mounts), return_exceptions=True)
        animes: List[AnimeInfo] = []
        for part in parts:
            if isinstance(part, Exception):
                logger.warning("Consumet catálogo falhou: %s", part)
                continue
            animes.extend(part)
        return animes

    async def get_episode_streams(self, anime: AnimeInfo, number: int) -> List[StreamSource]:
        resolved = await self._resolve(anime)
        if not resolved:
            return []
        mount, info = resolved
        episode = self._pick_episode(info.get("episodes") or [], number)
        if not episode or episode.get("id") is None:
            return []
        data = await self._fetch(f"/anime/{mount}/watch/{quote(str(episode['id']), safe='')}")
        if not isinstance(data, dict):
            return []
        headers = {k.lower(): v for k, v in (data.get("headers") or {}).items()}
        referer = headers.get("referer") or "default"
        out: List[StreamSource] = []
        for s in (data.get("sources") or []) + (data.get("sourcesBackup") or []):
            url = s.get("url") if isinstance(s, dict) else None
            if not url:
                continue
            out.append(
                StreamSource(
                    site_name=f"{self.name}:{mount}",
                    url=url,
                    is_m3u8=".m3u8" in url,
                    quality=[str(s.get("quality") or "auto")],
                    servers=[referer],
                    last_checked=datetime.now(),
                )
            )
        return out


# ==================== PROVEDOR ANIVAULT ====================
# A Anivault-API é outra API (Express), com rotas diferentes do Consumet:
#   /api/search?q=            -> busca (AniList), devolve id AniList
#   /api/info?anilistId=      -> malId e siteIds
#   /api/mal/anime/{malId}    -> detalhes (título, sinopse, capa, episódios...)
#   /api/watch/{fonte}/{anilistId}/{ep}/{sub|dub} -> m3u8 + proxy HLS
DEFAULT_ANIVAULT = "http://127.0.0.1:3000"
DEFAULT_ANIVAULT_SOURCES = ("megaplay", "anikoto")


class AnivaultProvider(BaseProvider):
    kind = "stream"
    priority = 20
    needs_probe = False

    def __init__(self, base_url: str, sources: List[str]):
        super().__init__("Anivault", base_url, delay_range=(0.2, 0.6))
        self.sources = sources
        self.last_search_report: Dict[str, Any] = {}

    async def initialize(self):
        """Sessão própria com timeout maior: o scrape do MAL pode passar de 20s."""
        if self.session is None or self.session.closed:
            self.session = aiohttp.ClientSession(
                headers=self.headers,
                timeout=aiohttp.ClientTimeout(total=45)
            )

    async def probe(self) -> bool:
        data = await self._json(f"{self.base_url}/api/health")
        ok = isinstance(data, dict) and data.get("status") == "ok"
        self.is_healthy = ok
        return ok

    async def search(self, query: str, limit: int = 20) -> List[AnimeInfo]:
        data = await self._json(f"{self.base_url}/api/search", params={"q": query})
        errors: List[str] = []
        out: List[AnimeInfo] = []
        if data is None:
            errors.append(self.last_error or "falha ao consultar")
        else:
            for item in (data.get("results") or []) if isinstance(data, dict) else []:
                if not isinstance(item, dict):
                    continue
                alid = item.get("id")
                title = item.get("title")
                if not alid or not title:
                    continue
                external_ids: Dict[str, Any] = {"anilist": str(alid)}
                if item.get("malId"):
                    external_ids["mal"] = str(item["malId"])
                out.append(AnimeInfo(
                    id=f"anivault:{alid}",
                    title=str(title),
                    image_url=item.get("coverImage") or None,
                    type=str(item.get("format") or "TV"),
                    episodes=item.get("episodes"),
                    status=str(item.get("status") or "Unknown"),
                    external_ids=external_ids,
                    source_metadata={
                        "site": "Anivault",
                        "mount": "anivault",
                        "anilist_id": str(alid),
                    },
                ))
        self.last_search_report = {"anivault": {"results": len(out), "errors": errors}}
        return out[:limit]

    async def get_anime(self, anime_key: str) -> Optional[AnimeInfo]:
        if not anime_key.startswith("anivault:"):
            return None
        alid = anime_key.split(":", 1)[1].strip()
        if not alid.isdigit():
            return None
        info = await self._json(f"{self.base_url}/api/info", params={"anilistId": alid})
        if not isinstance(info, dict) or info.get("error"):
            return None
        mal_id = info.get("malId")
        mal: Dict[str, Any] = {}
        if mal_id:
            got = await self._json(f"{self.base_url}/api/mal/anime/{mal_id}")
            if isinstance(got, dict):
                mal = got
            else:
                logger.warning("Anivault: sem detalhes do MAL para %s (%s)", alid, self.last_error)
        aired = mal.get("aired") or ""
        year = None
        m = re.search(r"\d{4}", str(aired)) or re.search(r"\d{4}", str(mal.get("premiered") or ""))
        if m:
            year = int(m.group(0))
        season = str(mal.get("premiered") or "").split(" ")[0] or None
        try:
            rating = float(mal["score"]) if mal.get("score") is not None else None
        except (TypeError, ValueError):
            rating = None
        title = mal.get("title") or info.get("title")
        if not title:
            return None
        external_ids: Dict[str, Any] = {"anilist": alid}
        if mal_id:
            external_ids["mal"] = str(mal_id)
        return AnimeInfo(
            id=f"anivault:{alid}",
            title=str(title),
            title_english=mal.get("titleEnglish") or None,
            title_japanese=mal.get("titleJapanese") or None,
            synopsis=mal.get("synopsis") or None,
            image_url=mal.get("image") or None,
            type=str(mal.get("type") or "TV"),
            episodes=mal.get("episodes") or info.get("episodeCount"),
            status=str(mal.get("status") or "Unknown"),
            genres=[str(g) for g in mal.get("genres") or []],
            rating=rating,
            year=year,
            season=season,
            studios=[str(s) for s in mal.get("studios") or []],
            external_ids=external_ids,
            source_metadata={
                "site": "Anivault",
                "mount": "anivault",
                "anilist_id": alid,
                "mal_id": str(mal_id) if mal_id else None,
            },
        )

    async def get_episode_streams(self, anime: AnimeInfo, number: int) -> List[StreamSource]:
        alid = (anime.external_ids or {}).get("anilist")
        if not alid and anime.id.startswith("anivault:"):
            alid = anime.id.split(":", 1)[1]
        if not alid:
            return []
        out: List[StreamSource] = []
        for source in self.sources:
            for kind in ("sub", "dub"):
                url = f"{self.base_url}/api/watch/{source}/{quote(str(alid), safe='')}/{number}/{kind}"
                data = await self._json(url)
                if not isinstance(data, dict) or data.get("error"):
                    continue
                m3u8 = data.get("m3u8")
                proxy = data.get("hlsProxyUrl")
                ref = data.get("embedUrl")
                if not m3u8 and not proxy:
                    continue
                refs = [ref] if ref else []
                if m3u8:
                    out.append(StreamSource(
                        site_name=f"Anivault:{source}",
                        url=m3u8,
                        is_m3u8=".m3u8" in m3u8,
                        quality=[kind],
                        servers=refs,
                        last_checked=datetime.now(),
                    ))
                if proxy:
                    out.append(StreamSource(
                        site_name=f"Anivault:{source} (proxy)",
                        url=proxy,
                        is_m3u8=True,
                        quality=[kind],
                        servers=refs,
                        last_checked=datetime.now(),
                    ))
                break
            if out:
                break
        return out


# ==================== API FASTAPI ====================
_consumet_bases = [
    b.strip() for b in os.getenv("CONSUMET_BASES", ",".join(DEFAULT_CONSUMET)).split(",") if b.strip()
]
consumet_provider: Optional[ConsumetProvider] = ConsumetProvider(_consumet_bases) if _consumet_bases else None
anivault_provider = AnivaultProvider(
    os.getenv("ANIVAULT_URL", DEFAULT_ANIVAULT),
    [s.strip() for s in os.getenv("ANIVAULT_SOURCES", ",".join(DEFAULT_ANIVAULT_SOURCES)).split(",") if s.strip()],
)
providers: List[BaseProvider] = sorted(
    [p for p in (consumet_provider, anivault_provider) if p is not None],
    key=lambda p: p.priority,
    reverse=True,
)


def _provider_for(anime_id: str) -> Optional[BaseProvider]:
    """Escolhe o provedor pelo prefixo do id ('anivault:...' ou 'mount:...' do Consumet)."""
    if anime_id.startswith("anivault:"):
        return anivault_provider
    return consumet_provider

anime_cache: Dict[str, AnimeInfo] = {}
episode_cache: Dict[str, tuple] = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    for p in providers:
        await p.initialize()
    logger.info(
        "Anime API started (providers=%s, bases=%s, anivault=%s)",
        [p.name for p in providers],
        consumet_provider.bases if consumet_provider else [],
        anivault_provider.base_url,
    )
    try:
        yield
    finally:
        for p in providers:
            await p.close()
        logger.info("Anime API stopped")


app = FastAPI(
    title="FunAnim API",
    description="API pessoal para busca e streaming de animes (Anivault e Consumet) que serve o site FunAnim",
    version="2.1.0",
    lifespan=lifespan,
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Modelos Pydantic
class SearchRequest(BaseModel):
    query: str


class EpisodeRequest(BaseModel):
    anime_id: str
    episode_number: int


class ErrorResponse(BaseModel):
    error: str
    detail: Optional[str] = None


async def _get_anime(anime_id: str) -> Optional[AnimeInfo]:
    cached = anime_cache.get(anime_id)
    if cached and is_fresh(cached.last_updated, 3600):
        return cached
    # AnimeFire IDs don't contain a colon (they are slugs)
    if ":" not in anime_id:
        try:
            details = await animefire.get_details(anime_id)
            if details:
                data = details.get("data", details) if isinstance(details, dict) else details
                if isinstance(data, dict):
                    hero = data.get("hero", {})
                    if hero:
                        ai = _af_to_animeinfo(hero)
                        ep_count = len(_af_episode_map(data))
                        if ep_count:
                            ai.episodes = ep_count
                        ai.last_updated = datetime.now()
                        anime_cache[anime_id] = ai
                        return ai
        except Exception as e:
            logger.error(f"AnimeFire get_anime error: {e}")
        return None
    p = _provider_for(anime_id)
    if p is None:
        return None
    anime = await p.get_anime(anime_id)
    if anime:
        anime.last_updated = datetime.now()
        anime_cache[anime_id] = anime
    return anime


def _title_keys(a: AnimeInfo) -> set:
    return {k for k in (norm_title(a.title), norm_title(a.title_english), norm_title(a.title_japanese)) if k}


@app.get("/health")
async def health_check():
    """Verifica se o Consumet e a Anivault respondem."""
    source_health: Dict[str, bool] = {}
    for p in providers:
        try:
            source_health[p.name] = bool(await p.probe())
        except Exception as e:
            p.last_error = str(e)
            source_health[p.name] = False
    healthy = sum(1 for ok in source_health.values() if ok)
    failing = next((p for p in providers if not source_health.get(p.name) and p.last_error), None)
    return {
        "status": "healthy" if healthy else "degraded",
        "healthy_sources": healthy,
        "total_sources": len(providers),
        "source_health": source_health,
        "mounts": consumet_provider.mounts if consumet_provider else [],
        "anivault_url": anivault_provider.base_url,
        "last_error": failing.last_error if failing else None,
    }


def _sem_acento(texto: str) -> str:
    """Remove acentos e espaços extras, sem mudar maiúsculas/minúsculas."""
    nfkd = unicodedata.normalize("NFKD", texto or "")
    return re.sub(r"\s+", " ", "".join(c for c in nfkd if not unicodedata.combining(c))).strip()


ANILIST_SEARCH_MULTI_QUERY = """
query ($search: String) {
  Page(perPage: 3) {
    media(search: $search, type: ANIME, isAdult: false) {
      title { romaji english native }
      synonyms
    }
  }
}
"""

_search_titles_cache: Dict[str, tuple] = {}


async def _anilist_search_titles(query: str, max_titles: int = 4) -> List[str]:
    """Títulos que o AniList associa ao termo (ajuda com erros de digitação)."""
    key = norm_title(query)
    if not key:
        return []
    hit = _search_titles_cache.get(key)
    if hit and is_fresh(hit[0], 3600):
        return hit[1]
    async def _once(term: str) -> List[str]:
        res: List[str] = []
        try:
            async with aiohttp.ClientSession(
                headers={"User-Agent": "FunAnim/1.0"},
                timeout=aiohttp.ClientTimeout(total=12),
            ) as session:
                async with session.post(
                    ANILIST_URL,
                    json={"query": ANILIST_SEARCH_MULTI_QUERY, "variables": {"search": term}},
                ) as resp:
                    if resp.status == 200:
                        payload = await resp.json(content_type=None)
                        page = ((payload or {}).get("data") or {}).get("Page") or {}
                        for media in page.get("media") or []:
                            t = media.get("title") or {}
                            for v in [t.get("romaji"), t.get("english"), t.get("native"), *(media.get("synonyms") or [])]:
                                if isinstance(v, str) and norm_title(v):
                                    res.append(v.strip())
                    else:
                        logger.warning("AniList busca: HTTP %s para %r", resp.status, term)
        except Exception as e:
            logger.warning("AniList busca falhou para %r: %s", term, e)
        return res

    titles = await _once(query)
    from_variant = False

    # Poucos resultados? Tenta variações simples do termo (prefixo e deleção de
    # um caractere) para tolerar erros de digitação.
    if not titles and len(query) >= 4:
        variantes = [query[:-1]]
        if len(query) >= 5:
            variantes.append(query[:-2])
        for v in variantes:
            if not v or v == query:
                continue
            cand = await _once(v)
            if not cand:
                continue
            # Só aceita a variação se o título encontrado for parecido com o termo.
            # Compara também palavra por palavra, para tolerar erros de digitação.
            melhor = 0.0
            qn = norm_title(query)
            for t in cand:
                melhor = max(melhor, _title_ratio(query, t))
                for palavra in norm_title(t).split():
                    melhor = max(melhor, difflib.SequenceMatcher(None, qn, palavra).ratio())
            if melhor >= 0.72:
                titles = cand
                from_variant = True
                break

    seen = {key}
    out: List[str] = []
    for t in titles:
        k = norm_title(t)
        if k and k not in seen:
            seen.add(k)
            out.append(t)
    out = out[:max_titles]
    _search_titles_cache[key] = (datetime.now(), out)
    return out


@app.get("/search")
async def search_animes(
    q: str = Query(..., min_length=1, max_length=100, description="Termo de busca"),
    limit: int = Query(10, ge=1, le=50, description="Número máximo de resultados"),
    offset: int = Query(0, ge=0, description="Offset para paginação")
):
    """Busca animes em todos os provedores (AnimeFire, Anivault e mounts Consumet).

    Tolera acentos e pequenos erros de digitação: quando o termo digitado traz
    poucos resultados, tenta de novo sem acento e com os títulos que o AniList
    associa ao termo (romaji, inglês, japonês e sinônimos).
    """
    try:
        limite = limit + offset
        seen_ids: set = set()
        results: List[AnimeInfo] = []
        sources: Dict[str, Any] = {}

        async def buscar(termo: str) -> None:
            if not termo.strip():
                return
            # Cada API devolve a sua lista; nada é descartado por título repetido.
            # O mesmo anime pode aparecer em várias APIs (fontes diferentes, como
            # dublado em uma e legendado em outra), e isso é proposital.
            api_lists: List[List[AnimeInfo]] = []
            for p in providers:
                try:
                    part = await p.search(termo, limit=limite)
                except Exception as e:
                    logger.error(f"Search error ({p.name}): {e}")
                    sources[p.name.lower()] = {"results": 0, "errors": [str(e)]}
                    continue
                report = getattr(p, "last_search_report", {}) or {}
                if p is consumet_provider:
                    sources.update(report)
                else:
                    sources[p.name.lower()] = report.get(p.name.lower(), {})
                lst: List[AnimeInfo] = []
                for anime in part:
                    if not anime or not anime.id or anime.id in seen_ids:
                        continue
                    seen_ids.add(anime.id)
                    anime.last_updated = datetime.now()
                    anime_cache[anime.id] = anime
                    lst.append(anime)
                api_lists.append(lst)

            # Buscar também no animefire (animes dublados/legendados).
            af_list: List[AnimeInfo] = []
            try:
                af_items = await animefire.search(termo, limit=limite)
                for item in af_items:
                    if not isinstance(item, dict) or not item.get("id"):
                        continue
                    ai = _af_to_animeinfo(item)
                    if not ai.id or ai.id in seen_ids:
                        continue
                    seen_ids.add(ai.id)
                    ai.last_updated = datetime.now()
                    anime_cache[ai.id] = ai
                    af_list.append(ai)
            except Exception as e:
                logger.error(f"Search error (animefire): {e}")

            # AnimeFire vem primeiro; depois as APIs se alternam (uma de cada vez)
            # para todas aparecerem no resultado mesmo com limite pequeno.
            api_lists.insert(0, af_list)
            idx = 0
            while len(results) < limite:
                added = False
                for lst in api_lists:
                    if idx < len(lst):
                        results.append(lst[idx])
                        added = True
                        if len(results) >= limite:
                            break
                if not added:
                    break
                idx += 1

        await buscar(q)

        # Poucos resultados? Tenta variações: sem acento e títulos do AniList.
        if len(results) < max(limit, 4):
            alternativos: List[str] = []
            sem_acento = _sem_acento(q)
            if sem_acento and norm_title(sem_acento) != norm_title(q):
                alternativos.append(sem_acento)
            for t in await _anilist_search_titles(q):
                if all(norm_title(t) != norm_title(a) for a in alternativos) and norm_title(t) != norm_title(q):
                    alternativos.append(t)
            for alt in alternativos[:3]:
                if len(results) >= max(limit, 4):
                    break
                await buscar(alt)

        page = results[offset:offset + limit]
        for anime in page:
            anime.last_updated = datetime.now()
            anime_cache[anime.id] = anime
        return {
            "query": q,
            "total_found": len(results),
            "returned": len(page),
            "sources": sources,
            "animes": [anime.to_dict() for anime in page]
        }
    except Exception as e:
        logger.error(f"Search error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/anime/{anime_id}")
async def get_anime_details(anime_id: str):
    """Detalhes de um anime. Formato do id: 'mount:consumet_id' (ex.: animekai:naruto-xyz)."""
    try:
        anime_info = await _get_anime(anime_id)
        if not anime_info:
            raise HTTPException(status_code=404, detail="Anime not found")
        return {
            "anime": anime_info.to_dict(),
            "source": anime_info.source_metadata.get('site', 'unknown')
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Get anime details error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/anime/{anime_id}/episode/{episode_number}/streams")
async def get_episode_streams(
    request: Request,
    anime_id: str = Path(..., description="ID do anime"),
    episode_number: int = Path(..., ge=1, description="Número do episódio"),
    include_fallback: bool = Query(True, description="Incluir streams de fallback")
):
    """Obtém streams do episódio em todas as APIs (AnimeFire, Anivault, Consumet).

    As APIs trabalham juntas: o anime aberto por uma API também busca fontes nas
    outras, então o seletor de fonte mostra todas as opções (dublado/legendado).
    """
    cache_key = f"{anime_id}_ep{episode_number}"
    hit = episode_cache.get(cache_key)
    if hit and is_fresh(hit[0], 1800):
        streams = hit[1]
    else:
        # AnimeFire IDs não contêm dois-pontos (são slugs)
        is_af = ":" not in anime_id
        anime = await _get_anime(anime_id)
        if anime is None and not is_af:
            raise HTTPException(status_code=404, detail="Anime not found")

        direct_anivault = anime_id.startswith("anivault:")
        tasks = [_af_streams_for_anime(request, anime, episode_number, direct_slug=anime_id if is_af else None)]
        names = ["animefire"]
        if anime is not None:
            tasks.append(_anivault_streams_for_anime(anime, episode_number, direct=direct_anivault))
            names.append("anivault")
            tasks.append(_consumet_streams_for_anime(anime, episode_number))
            names.append("consumet")

        results = await asyncio.gather(*tasks, return_exceptions=True)
        by_api: Dict[str, List[StreamSource]] = {}
        for name, res in zip(names, results):
            if isinstance(res, Exception):
                logger.warning("Fontes de %s falharam para %s: %s", name, anime_id, res)
                continue
            by_api[name] = res or []

        # A API do anime aberto vem primeiro; as outras complementam as fontes.
        if is_af or anime is None:
            order = ["animefire", "anivault", "consumet"]
        elif direct_anivault:
            order = ["anivault", "animefire", "consumet"]
        else:
            order = ["consumet", "animefire", "anivault"]

        streams = []
        seen_keys: set = set()
        for name in order:
            for s in by_api.get(name, []):
                key = (s.site_name, s.url)
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                streams.append(s)

        if is_af and anime is None and not streams:
            raise HTTPException(status_code=404, detail="Episode not found in AnimeFire")
        if streams:
            episode_cache[cache_key] = (datetime.now(), streams)

    streaming = AnimeEpisodeStreaming(
        anime_id=anime_id,
        episode_number=episode_number,
        streams=streams,
        fallback_streams=streams[1:] if include_fallback else [],
        primary_stream=streams[0] if streams else None,
        all_sources_available=bool(streams),
        last_scraped=datetime.now(),
    )
    return streaming.to_dict()


# ==================== LANÇAMENTOS RECENTES POR GÊNERO ====================
# Os lançamentos vêm do AniList (temporada atual, ordenados por popularidade).
# O id devolvido é "anivault:{id AniList}", então detalhes e episódios usam o provedor Anivault.
DISCOVER_TTL = 1800          # 30 minutos de cache
DISCOVER_POR_GENERO = 12     # máximo de animes por gênero

DISCOVER_QUERY = """
query ($season: MediaSeason, $seasonYear: Int) {
  Page(perPage: 50) {
    media(type: ANIME, season: $season, seasonYear: $seasonYear, sort: POPULARITY_DESC, isAdult: false) {
      id
      title { romaji english native }
      description(asHtml: false)
      coverImage { extraLarge large }
      genres
      episodes
      format
      status
      averageScore
      season
      seasonYear
      studios(isMain: true) { nodes { name } }
    }
  }
}
"""

# Ordem em que os gêneros aparecem na página principal.
GENRE_ORDER = [
    "Action", "Adventure", "Fantasy", "Comedy", "Drama", "Romance",
    "Sci-Fi", "Mystery", "Supernatural", "Slice of Life", "Horror", "Sports",
]
GENRE_LABELS = {
    "Action": "Ação",
    "Adventure": "Aventura",
    "Fantasy": "Fantasia",
    "Comedy": "Comédia",
    "Drama": "Drama",
    "Romance": "Romance",
    "Sci-Fi": "Ficção Científica",
    "Mystery": "Mistério",
    "Supernatural": "Sobrenatural",
    "Slice of Life": "Slice of Life",
    "Horror": "Terror",
    "Sports": "Esporte",
}
SEASON_LABELS = {"WINTER": "Inverno", "SPRING": "Primavera", "SUMMER": "Verão", "FALL": "Outono"}

_discover_cache: Dict[str, Any] = {"key": None, "when": None, "payload": None}


def _current_season() -> tuple:
    """Temporada de anime atual (estações do hemisfério norte, como no AniList)."""
    now = datetime.now()
    if now.month <= 3:
        return "WINTER", now.year
    if now.month <= 6:
        return "SPRING", now.year
    if now.month <= 9:
        return "SUMMER", now.year
    return "FALL", now.year


def _clean_synopsis(text: Any) -> Optional[str]:
    """Remove as tags HTML da sinopse do AniList e normaliza os espaços."""
    if not isinstance(text, str):
        return None
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip() or None


def _anilist_to_anime(item: Dict[str, Any]) -> Optional[AnimeInfo]:
    """Converte um anime do AniList no mesmo formato usado pela API."""
    if not isinstance(item, dict):
        return None
    alid = item.get("id")
    title_obj = item.get("title") or {}
    title = title_obj.get("romaji") or title_obj.get("english") or title_obj.get("native")
    if not alid or not title:
        return None
    cover = item.get("coverImage") or {}
    average = item.get("averageScore")
    try:
        score = float(average) if average is not None else None
    except (TypeError, ValueError):
        score = None
    studios = [
        str(s["name"])
        for s in ((item.get("studios") or {}).get("nodes") or [])
        if isinstance(s, dict) and s.get("name")
    ]
    return AnimeInfo(
        id=f"anivault:{alid}",
        title=str(title),
        title_english=title_obj.get("english") or None,
        title_japanese=title_obj.get("native") or None,
        synopsis=_clean_synopsis(item.get("description")),
        image_url=cover.get("extraLarge") or cover.get("large") or None,
        type=str(item.get("format") or "TV"),
        episodes=item.get("episodes"),
        status=str(item.get("status") or "Unknown"),
        genres=[str(g) for g in item.get("genres") or [] if g],
        rating=round(score / 10, 2) if score is not None else None,
        year=item.get("seasonYear") or None,
        season=item.get("season") or None,
        studios=studios,
        score=score,
        external_ids={"anilist": str(alid)},
        source_metadata={
            "site": "AniList",
            "mount": "anivault",
            "anilist_id": str(alid),
            "discover": True,
        },
    )


async def _anilist_season(season: str, year: int) -> Optional[List[Dict[str, Any]]]:
    """Busca os animes da temporada no AniList. Devolve None se a consulta falhar."""
    try:
        async with aiohttp.ClientSession(
            headers={"User-Agent": "FunAnim/1.0"},
            timeout=aiohttp.ClientTimeout(total=25),
        ) as session:
            async with session.post(
                ANILIST_URL,
                json={"query": DISCOVER_QUERY, "variables": {"season": season, "seasonYear": year}},
            ) as resp:
                if resp.status != 200:
                    logger.warning("AniList discover: HTTP %s", resp.status)
                    return None
                payload = await resp.json(content_type=None)
    except Exception as e:
        logger.warning("AniList discover falhou: %s", e)
        return None
    page = ((payload or {}).get("data") or {}).get("Page") or {}
    media = page.get("media")
    return media if isinstance(media, list) else None


@app.get("/discover")
async def discover_animes():
    """Lançamentos da temporada atual, agrupados por gênero (dados do AniList)."""
    season, year = _current_season()
    key = f"{season}:{year}"
    now = datetime.now()
    if _discover_cache["key"] == key and is_fresh(_discover_cache["when"], DISCOVER_TTL):
        return _discover_cache["payload"]

    media = await _anilist_season(season, year)
    if media is None:
        # Se o AniList falhar, ainda serve a última lista guardada (se existir).
        if _discover_cache["payload"]:
            stale = dict(_discover_cache["payload"])
            stale["stale"] = True
            return stale
        raise HTTPException(status_code=502, detail="Não foi possível buscar os lançamentos no AniList")
    if not media:
        raise HTTPException(status_code=502, detail="O AniList não devolveu lançamentos para esta temporada")

    animes = [a for a in (_anilist_to_anime(item) for item in media) if a]
    for anime in animes:
        anime.last_updated = now
        anime_cache[anime.id] = anime

    grouped: Dict[str, List[AnimeInfo]] = {}
    for anime in animes:
        for genre in anime.genres:
            if genre in GENRE_LABELS:
                grouped.setdefault(genre, []).append(anime)

    sections = [
        {
            "key": genre,
            "name": GENRE_LABELS[genre],
            "animes": [a.to_dict() for a in grouped[genre][:DISCOVER_POR_GENERO]],
        }
        for genre in GENRE_ORDER
        if grouped.get(genre)
    ]

    # Seções Dublados e Legendados: juntam as APIs.
    # Os legendados do AnimeFire vêm primeiro; os animes da temporada do AniList
    # e os legendados das outras APIs (Anivault/Consumet) entram só quando o
    # AnimeFire não tem o mesmo anime.
    try:
        af_secoes, outras_leg = await asyncio.gather(
            _buscar_animefire_secoes(),
            _buscar_outras_apis_legendados(),
            return_exceptions=True,
        )
        if isinstance(af_secoes, Exception):
            logger.error(f"Erro ao buscar AnimeFire: {af_secoes}")
            af_secoes = {}
        if isinstance(outras_leg, Exception):
            logger.warning(f"Erro ao buscar legendados das outras APIs: {outras_leg}")
            outras_leg = []
        secoes_combinadas = (
            ("dublados", "Dublados", af_secoes.get("dublados") or []),
            (
                "legendados",
                "Legendados",
                _merge_animes_af_first(af_secoes.get("legendados") or [], animes + outras_leg),
            ),
        )
        for key, name, lista in secoes_combinadas:
            if lista:
                sections.append({
                    "key": key,
                    "name": name,
                    "animes": [a.to_dict() for a in lista],
                })
    except Exception as e:
        logger.error(f"Erro ao buscar AnimeFire: {e}")

    payload = {
        "season": season,
        "season_year": year,
        "season_label": SEASON_LABELS.get(season, season),
        "updated_at": now.isoformat(),
        "total_animes": len(animes),
        "featured": animes[0].to_dict() if animes else None,
        "genres": sections,
    }
    _discover_cache.update({"key": key, "when": now, "payload": payload})
    return payload


@app.get("/stats")
async def get_stats():
    """Estatísticas da API e estado das bases."""
    now = time.time()
    return {
        "cached_animes": len(anime_cache),
        "cached_episodes": len(episode_cache),
        "active_providers": sum(1 for p in providers if p.is_healthy),
        "total_providers": len(providers),
        "providers": [{"name": p.name, "healthy": p.is_healthy} for p in providers],
        "resolved_animes": len(consumet_provider._resolved) if consumet_provider else 0,
        "bases": [
            {"url": b, "cooldown": consumet_provider._dead_until.get(b, 0) > now}
            for b in (consumet_provider.bases if consumet_provider else [])
        ],
        "anivault_url": anivault_provider.base_url,
        "mounts": consumet_provider.mounts if consumet_provider else [],
    }




# ==================== ANIMEFIRE API INTEGRATION ====================

ANIMEFIRE_BASE = "https://api.animefire.one"


class AnimeFireClient:
    def __init__(self):
        self.base = ANIMEFIRE_BASE
        # Uma única sessão do cloudscraper é criada e reutilizada em todas as
        # chamadas (API, playlist e cada segmento do vídeo). Assim os cookies do
        # Cloudflare e as conexões são reaproveitados, sem refazer o desafio a
        # cada segmento.
        self._scraper = None
        self._scraper_lock = threading.Lock()

    def _get_scraper(self):
        """Devolve a sessão única do cloudscraper, criando-a na primeira vez."""
        if self._scraper is None:
            with self._scraper_lock:
                if self._scraper is None:
                    import cloudscraper
                    from requests.adapters import HTTPAdapter
                    scraper = cloudscraper.create_scraper(
                        browser="chrome",
                        delay=5,
                    )
                    # Pool maior para os segmentos HLS baixados em paralelo.
                    adapter = HTTPAdapter(pool_connections=10, pool_maxsize=32)
                    scraper.mount("https://", adapter)
                    scraper.mount("http://", adapter)
                    self._scraper = scraper
        return self._scraper

    def close(self):
        """Fecha a sessão única do cloudscraper (chamado ao encerrar o servidor)."""
        with self._scraper_lock:
            if self._scraper is not None:
                try:
                    self._scraper.close()
                except Exception:
                    pass
                self._scraper = None

    def _sync_get_json(self, path: str, **kwargs) -> Optional[dict]:
        from urllib.parse import urlencode
        try:
            proxy = None
            proxy_env = os.getenv("ANIMEFIRE_PROXY")
            if proxy_env:
                proxy = {"http": proxy_env, "https": proxy_env}
            scraper = self._get_scraper()
            # Sem User-Agent próprio: o cloudscraper já envia o UA do navegador.
            headers = {
                "Accept": "application/json, text/plain, */*",
                "Referer": "https://animefire.io/",
                "Origin": "https://animefire.io",
                "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.7",
            }
            url = self.base + path
            params = kwargs.get("params")
            if params:
                url = url + "?" + urlencode(params)
            req = scraper.get(url, headers=headers, proxies=proxy, timeout=30)
            if req.status_code == 200:
                return req.json()
            logger.warning("AnimeFire: HTTP %s para %s", req.status_code, path)
            return None
        except Exception as e:
            logger.error("AnimeFire client error: %s", e)
            return None

    async def _get_json(self, path: str, **kwargs) -> Optional[dict]:
        import asyncio
        return await asyncio.to_thread(self._sync_get_json, path, **kwargs)

    async def get_popular(self, page: int = 1) -> List[dict]:
        data = await self._get_json("/animes", params={"page": str(page)})
        if data and "data" in data:
            return data["data"]
        return []

    async def get_catalog(self, page: int = 1) -> Optional[dict]:
        """Página crua do catálogo /animes (inclui meta com total e última página)."""
        return await self._get_json("/animes", params={"page": str(page)})

    async def get_popular_all(self, pages: int = 5) -> List[dict]:
        """Busca várias páginas do catálogo em paralelo e remove IDs repetidos."""
        parts = await asyncio.gather(*(self.get_popular(p) for p in range(1, pages + 1)))
        items: List[dict] = []
        seen: set = set()
        for part in parts:
            for item in part:
                iid = item.get("id") if isinstance(item, dict) else None
                if iid and iid not in seen:
                    seen.add(iid)
                    items.append(item)
        return items

    async def search(self, query: str, limit: int = 24) -> List[dict]:
        data = await self._get_json("/animes/pesquisar", params={"q": query, "limit": str(limit), "page": "1"})
        if data:
            if isinstance(data, list):
                return data[:limit]
            if "data" in data:
                return data["data"][:limit]
            if "animes" in data:
                return data["animes"][:limit]
        return []

    async def get_details(self, slug: str) -> Optional[dict]:
        return await self._get_json(f"/anime/{slug}")

    async def get_episode_streams(self, slug: str, episode: str) -> List[dict]:
        data = await self._get_json(f"/episode/{episode}")
        if data and "data" in data:
            return data["data"].get("streams", [])
        return []

    def _sync_fetch_bytes(self, url: str) -> Optional[tuple]:
        """Baixa uma URL do CDN de vídeo (playlist/segmento) com os headers do AnimeFire."""
        try:
            proxy = None
            proxy_env = os.getenv("ANIMEFIRE_PROXY")
            if proxy_env:
                proxy = {"http": proxy_env, "https": proxy_env}
            scraper = self._get_scraper()
            headers = {
                "Accept": "*/*",
                "Referer": "https://animefire.io/",
                "Origin": "https://animefire.io",
                "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.7",
            }
            req = scraper.get(url, headers=headers, proxies=proxy, timeout=30)
            if req.status_code != 200:
                logger.warning("AnimeFire CDN: HTTP %s para %s", req.status_code, url[:100])
                return None
            return (req.content, req.headers.get("Content-Type", ""))
        except Exception as e:
            logger.error("AnimeFire CDN error: %s", e)
            return None

    async def fetch_bytes(self, url: str) -> Optional[tuple]:
        return await asyncio.to_thread(self._sync_fetch_bytes, url)


# Create global client
animefire = AnimeFireClient()


@app.on_event("shutdown")
async def animefire_shutdown():
    animefire.close()


_AF_CDN_HOSTS = ("akumast.net",)


def _af_is_cdn_url(url: str) -> bool:
    """Confere se a URL é do CDN de vídeo do AnimeFire (https em akumast.net)."""
    try:
        u = urlparse(url)
    except Exception:
        return False
    return u.scheme == "https" and u.hostname in _AF_CDN_HOSTS


@app.get("/animefire/hls")
async def animefire_hls(request: Request, url: str = Query(..., description="URL do CDN do AnimeFire")):
    """Proxy do CDN de vídeo do AnimeFire: reescreve a playlist HLS e repassa segmentos."""
    if not _af_is_cdn_url(url):
        raise HTTPException(status_code=400, detail="URL não suportada")
    fetched = await animefire.fetch_bytes(url)
    if not fetched:
        raise HTTPException(status_code=502, detail="CDN do AnimeFire não respondeu")
    body, content_type = fetched
    head = body[:300].lstrip().decode("utf-8", "ignore")
    if head.startswith("#EXTM3U"):
        base_url = str(request.base_url).rstrip("/")

        def proxied(target: str) -> str:
            return base_url + "/animefire/hls?url=" + quote(urljoin(url, target), safe="")

        out: List[str] = []
        for line in body.decode("utf-8", "ignore").splitlines():
            s = line.strip()
            if s.startswith("#"):
                out.append(re.sub(r'URI="([^"]+)"', lambda m: 'URI="' + proxied(m.group(1)) + '"', line))
            elif s:
                out.append(proxied(s))
        return Response(content="\n".join(out), media_type="application/vnd.apple.mpegurl")
    return Response(content=body, media_type=content_type or "video/mp4")


@app.get("/animefire/popular")
async def animefire_popular(page: int = 1):
    """Popular anime do AnimeFire"""
    try:
        items = await animefire.get_popular(page)
        return {"animes": items, "source": "animefire"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/animefire/catalogo")
async def animefire_catalogo(page: int = Query(1, ge=1, description="Página do catálogo (30 animes por página)")):
    """Catálogo completo do AnimeFire, paginado (o site tem ~117 páginas)."""
    try:
        raw = await animefire.get_catalog(page)
        items = raw.get("data") if isinstance(raw, dict) else None
        if not isinstance(items, list):
            raise HTTPException(status_code=502, detail="AnimeFire não respondeu")
        meta = raw.get("meta") or {}
        animes = []
        for item in items:
            ai = _af_to_animeinfo(item)
            if not ai.id:
                continue
            ai.last_updated = datetime.now()
            anime_cache[ai.id] = ai
            animes.append(ai.to_dict())
        return {
            "page": meta.get("current_page", page),
            "last_page": meta.get("last_page"),
            "total": meta.get("total"),
            "animes": animes,
            "source": "animefire",
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/animefire/search")
async def animefire_search(q: str, limit: int = 24):
    """Busca anime no AnimeFire"""
    try:
        items = await animefire.search(q, limit)
        return {"animes": items, "source": "animefire"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/animefire/details/{slug}")
async def animefire_details(slug: str):
    """Detalhes do anime no AnimeFire"""
    try:
        data = await animefire.get_details(slug)
        if data is None:
            raise HTTPException(status_code=404, detail="Anime not found")
        return {"anime": data, "source": "animefire"}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/animefire/streams/{slug}/{episode}")
async def animefire_streams(slug: str, episode: str):
    """Streams do episódio no AnimeFire"""
    try:
        streams = await animefire.get_episode_streams(slug, episode)
        return {"streams": streams, "source": "animefire"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))



# ==================== INTEGRAÇÃO ANIMEFIRE PARA DESCUBRIMENTO ====================

def _af_title_to_pt(titles: dict) -> str:
    """Extrai título preferindo PT-BR, então PT, então BR, então US/EN."""
    for lang in ["PT-BR", "PT", "BR", "US", "EN", "JP"]:
        if lang in titles and titles[lang] and titles[lang].strip():
            return titles[lang].strip()
    return list(titles.values())[0].strip() if titles else "Unknown"

def _af_status(status: str) -> str:
    """Converte status do animefire para o formato da API."""
    s = status.strip().lower()
    if s in ("completed", "finish"):
        return "Finished"
    if s in ("airing", "ongoing"):
        return "Airing"
    return "Unknown"

_af_episode_cache: Dict[str, Dict[int, str]] = {}

def _af_episode_map(data: dict) -> Dict[int, str]:
    """Mapeia número sequencial do episódio (1..N) para o ID no AnimeFire.
    A API reinicia a numeração em cada temporada (Black Clover S2 volta ao Ep. 1),
    então ordenamos por temporada/número e usamos a posição como número global."""
    eps = data.get("episodes") or []
    valid = [e for e in eps if isinstance(e, dict) and e.get("id")]
    def _key(e):
        try:
            return (int(e.get("season") or 0), int(float(e.get("number") or 0)))
        except (ValueError, TypeError):
            return (0, 0)
    valid.sort(key=_key)
    return {i + 1: str(e["id"]) for i, e in enumerate(valid)}

def _af_to_animeinfo(af_anime: dict) -> AnimeInfo:
    """Converte dados do animefire para o formato AnimeInfo."""
    # Gêneros - animefire já tem como lista
    genres = af_anime.get("genres", []) or []
    
    # Títulos
    titles = af_anime.get("titles", {}) or {}
    title = _af_title_to_pt(titles)
    title_english = titles.get("US") or titles.get("EN") or None
    title_japanese = titles.get("JP") or None
    
    # Status
    status = _af_status(af_anime.get("status", "unknown"))
    
    # Sinopse
    synopsis = af_anime.get("synopsis")
    audio = af_anime.get("audio")
    if audio:
        synopsis = (synopsis or "") + "\n\nÁudio: " + audio
    
    # Imagem (campo JSON é poster_src, não posterSrc)
    image_url = af_anime.get("poster_src")
    
    # Número de episódios (aproximado a partir de details)
    episodes = af_anime.get("episodes", 0)
    if episodes is None:
        episodes = 0
    
    # Ano
    published_at = af_anime.get("published_at")
    year = None
    if published_at:
        try:
            year = int(published_at[:4])
        except:
            year = None
    
    source_metadata: Dict[str, Any] = {"site": "AnimeFire"}
    if audio:
        source_metadata["audio"] = audio
    return AnimeInfo(
        id=af_anime.get("id", ""),
        title=title,
        title_japanese=title_japanese,
        title_english=title_english,
        synopsis=synopsis,
        image_url=image_url,
        type="TV",
        episodes=episodes if episodes else None,
        status=status,
        genres=genres,
        year=year,
        source_metadata=source_metadata,
    )

AF_DISCOVER_PAGES = 5  # 5 páginas x 30 = até 150 animes por seção


async def _buscar_animefire_secoes(pages: int = AF_DISCOVER_PAGES) -> Dict[str, List[AnimeInfo]]:
    """Busca várias páginas do catálogo AnimeFire e separa em Dublados e Legendados.
    Animes com áudio "Dublado & Legendado" entram nas duas listas."""
    try:
        items = await animefire.get_popular_all(pages=pages)
    except Exception as e:
        logger.error(f"Erro ao buscar catálogo AnimeFire: {e}")
        return {}
    dublados: List[AnimeInfo] = []
    legendados: List[AnimeInfo] = []
    for item in items:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        audio = str(item.get("audio", "")).lower()
        ai = _af_to_animeinfo(item)
        ai.last_updated = datetime.now()
        anime_cache[ai.id] = ai
        if "dublado" in audio:
            dublados.append(ai)
        if "legendado" in audio:
            legendados.append(ai)
    return {"dublados": dublados, "legendados": legendados}


async def _buscar_outras_apis_legendados() -> List[AnimeInfo]:
    """Legendados das outras APIs que o site usa (Anivault/Consumet).
    A Anivault usa os dados do AniList, que já entram pela temporada; o Consumet
    fornece o catálogo/recentes dos seus mounts. Listas vazias são ignoradas."""
    animes: List[AnimeInfo] = []
    if consumet_provider is not None:
        try:
            animes.extend(await consumet_provider.list_animes())
        except Exception as e:
            logger.warning("Consumet catálogo falhou: %s", e)
    saida: List[AnimeInfo] = []
    vistos: set = set()
    for anime in animes:
        chaves = _title_keys(anime)
        if not chaves or chaves & vistos:
            continue
        vistos |= chaves
        saida.append(anime)
    return saida


def _merge_animes_af_first(af_list: List[AnimeInfo], other_list: List[AnimeInfo]) -> List[AnimeInfo]:
    """Junta duas listas de animes; a primeira (AnimeFire) tem preferência.
    Um anime da outra API só entra se não existir um anime com o mesmo título."""
    merged: List[AnimeInfo] = list(af_list)
    vistos: set = set()
    for a in af_list:
        vistos |= _title_keys(a)
    for a in other_list:
        chaves = _title_keys(a)
        if not chaves or chaves & vistos:
            continue
        merged.append(a)
        vistos |= chaves
    return merged


# ==================== FONTES DE TODAS AS APIS ====================
# Cada anime pode ter fontes em qualquer API. Ao abrir um episódio, buscamos
# AnimeFire, Anivault e Consumet e juntamos tudo no seletor de fontes.

_af_slug_cache: Dict[str, tuple] = {}   # id do anime -> (quando, slug AnimeFire)
_av_match_cache: Dict[str, tuple] = {}  # id do anime -> (quando, AnimeInfo Anivault)


def _anime_title_refs(anime: AnimeInfo) -> List[str]:
    """Títulos do anime usados para procurá-lo nas outras APIs."""
    refs: List[str] = []
    for t in (anime.title, anime.title_english, anime.title_japanese):
        if t and norm_title(t) and t not in refs:
            refs.append(t)
    return refs


def _title_ratio(a: Optional[str], b: Optional[str]) -> float:
    na, nb = norm_title(a), norm_title(b)
    if not na or not nb:
        return 0.0
    return difflib.SequenceMatcher(None, na, nb).ratio()


def _best_title_match(anime: AnimeInfo, candidates: List[AnimeInfo], threshold: float = 0.62) -> Optional[AnimeInfo]:
    """Escolhe o candidato de outra API com o título mais parecido."""
    refs = _anime_title_refs(anime)
    if not refs:
        return None
    best: Optional[AnimeInfo] = None
    best_ratio = 0.0
    for cand in candidates:
        cand_refs = _anime_title_refs(cand)
        if not cand_refs:
            continue
        ratio = max(_title_ratio(r, c) for r in refs for c in cand_refs)
        if ratio > best_ratio:
            best, best_ratio = cand, ratio
    if best is not None and best_ratio >= threshold:
        return best
    return None


async def _af_streams_for_anime(
    request: Request,
    anime: Optional[AnimeInfo],
    episode_number: int,
    direct_slug: Optional[str] = None,
) -> List[StreamSource]:
    """Streams do AnimeFire: direto pelo slug ou procurando o anime pelo título."""
    slug = direct_slug
    if not slug:
        if anime is None:
            return []
        hit = _af_slug_cache.get(anime.id)
        if hit and is_fresh(hit[0], 3600):
            slug = hit[1]
        else:
            for q in _anime_title_refs(anime)[:2]:
                try:
                    items = await animefire.search(q, limit=10)
                except Exception as e:
                    logger.warning("AnimeFire busca falhou (%s): %s", q, e)
                    items = []
                cands: List[AnimeInfo] = []
                for item in items:
                    if isinstance(item, dict) and item.get("id"):
                        ai = _af_to_animeinfo(item)
                        if ai.id:
                            cands.append(ai)
                best = _best_title_match(anime, cands)
                if best and best.id:
                    slug = best.id
                    _af_slug_cache[anime.id] = (datetime.now(), slug)
                    break
        if not slug:
            return []

    ep_map = _af_episode_cache.get(slug)
    if not ep_map or episode_number not in ep_map:
        try:
            details = await animefire.get_details(slug)
        except Exception as e:
            logger.warning("AnimeFire detalhes falharam (%s): %s", slug, e)
            return []
        data = details.get("data", details) if isinstance(details, dict) else details
        if not isinstance(data, dict) or not data.get("episodes"):
            return []
        ep_map = _af_episode_map(data)
        _af_episode_cache[slug] = ep_map
    ep_id = ep_map.get(episode_number)
    if not ep_id:
        return []

    try:
        af_streams = await animefire.get_episode_streams(slug, ep_id)
    except Exception as e:
        logger.warning("AnimeFire streams falharam (%s ep %s): %s", slug, episode_number, e)
        return []

    base_url = str(request.base_url).rstrip("/")
    out: List[StreamSource] = []
    for s in af_streams:
        url = s.get("url") if isinstance(s, dict) else None
        if not url:
            continue
        audio = s.get("audio", "")
        site_name = "AnimeFire:" + ("Dublado" if audio == "dublado" else "Legendado")
        stream_url = url
        is_hls = ".m3u8" in url
        # O CDN do AnimeFire entrega uma playlist HLS fMP4 com cara de imagem
        # (.jpg). Passamos pelo proxy do backend para mandar Referer/Origin e
        # evitar CORS; o hls.js lê a playlist e os segmentos daqui.
        if _af_is_cdn_url(url):
            stream_url = base_url + "/animefire/hls?url=" + quote(url, safe="")
            is_hls = True
        out.append(
            StreamSource(
                site_name=site_name,
                url=stream_url,
                is_m3u8=is_hls,
                quality=[audio or "auto"],
                servers=[],
                last_checked=datetime.now(),
            )
        )
    return out


async def _anivault_streams_for_anime(
    anime: AnimeInfo,
    episode_number: int,
    direct: bool = False,
) -> List[StreamSource]:
    """Streams da Anivault: direto pelo id AniList ou procurando pelo título."""
    if anivault_provider is None:
        return []
    if direct:
        try:
            return await anivault_provider.get_episode_streams(anime, episode_number)
        except Exception as e:
            logger.warning("Anivault streams falharam para %s: %s", anime.id, e)
            return []
    hit = _av_match_cache.get(anime.id)
    matched = hit[1] if hit and is_fresh(hit[0], 3600) else None
    if matched is None:
        for q in _anime_title_refs(anime)[:2]:
            try:
                cands = await anivault_provider.search(q, limit=10)
            except Exception as e:
                logger.warning("Anivault busca falhou (%s): %s", q, e)
                continue
            best = _best_title_match(anime, cands, threshold=0.65)
            if best:
                matched = best
                _av_match_cache[anime.id] = (datetime.now(), best)
                break
    if matched is None:
        return []
    try:
        return await anivault_provider.get_episode_streams(matched, episode_number)
    except Exception as e:
        logger.warning("Anivault streams falharam para %s: %s", anime.id, e)
        return []


async def _consumet_streams_for_anime(anime: AnimeInfo, episode_number: int) -> List[StreamSource]:
    """Streams do Consumet: direto pelo id ou resolvendo pelos ids externos/títulos."""
    if consumet_provider is None:
        return []
    try:
        return await consumet_provider.get_episode_streams(anime, episode_number)
    except Exception as e:
        logger.warning("Consumet streams falharam para %s: %s", anime.id, e)
        return []


# ==================== SITE (ARQUIVOS ESTÁTICOS) ====================
# O mount vem depois das rotas da API, então /search, /discover, /anime... continuam valendo.
WEB_DIR = FilePath(__file__).resolve().parent / "web"
if WEB_DIR.is_dir():
    app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="funanim")
else:
    logger.warning("Pasta do site não encontrada: %s", WEB_DIR)


# ==================== Ponto de Entrada Principal ====================
if __name__ == "__main__":
    host = "0.0.0.0"
    port = int(os.getenv("PORT", "8000"))
    logger.info(f"Starting Anime Scraper API on {host}:{port}")
    uvicorn.run(app, host=host, port=port)
