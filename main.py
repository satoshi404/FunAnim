# API pessoal de animes (FastAPI + Consumet + Anivault) e site FunAnim.
# Uso: pip install -r requirements.txt; uvicorn main:app --host 0.0.0.0 --port 8000

import asyncio
import difflib
import html
import logging
import os
import re
import time
import unicodedata
from contextlib import asynccontextmanager
from dataclasses import dataclass, asdict, field
from datetime import datetime
from pathlib import Path as FilePath
from typing import Optional, List, Dict, Any
from urllib.parse import quote

import aiohttp
from fastapi import FastAPI, HTTPException, Path, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import uvicorn

# ==================== CONFIGURACAO E LOGGING ====================
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)


# ==================== ANIMEFIRE API INTEGRATION ====================

ANIMEFIRE_BASE = "https://api.animefire.one"


class AnimeFireClient:
    def __init__(self):
        self.base = ANIMEFIRE_BASE
        self.session = None

    async def _get_session(self):
        if self.session is None or self.session.closed:
            self.session = aiohttp.ClientSession(
                headers={
                    "User-Agent": "Mozilla/5.0 (compatible; FunAnim/1.0)",
                    "Accept": "application/json",
                }
            )
        return self.session

    async def close(self):
        if self.session and not self.session.closed:
            await self.session.close()

    async def get_popular(self, page: int = 1):
        """Get popular/anime listing"""
        session = await self._get_session()
        url = self.base + "/animes"
        params = {"page": str(page), "v": "3"}
        async with session.get(url, params=params) as resp:
            if resp.status != 200:
                return []
            data = await resp.json()
            return data.get("data", [])

    async def get_anime_details(self, slug: str):
        """Get anime details by slug"""
        session = await self._get_session()
        url = self.base + "/animes/" + slug
        async with session.get(url) as resp:
            if resp.status != 200:
                return None
            return await resp.json()

    async def get_episode_streams(self, slug: str, episode: str):
        """Get episode stream URLs"""
        session = await self._get_session()
        url = self.base + "/animes/" + slug + "/" + episode
        async with session.get(url) as resp:
            if resp.status != 200:
                return []
            data = await resp.json()
            return data.get("data", [])

    async def search(self, query: str, limit: int = 24):
        """Search for anime"""
        session = await self._get_session()
        url = self.base + "/animes"
        params = {"q": query, "limit": str(limit)}
        async with session.get(url, params=params) as resp:
            if resp.status != 200:
                return []
            data = await resp.json()
            return data.get("animes", [])


# Create global client
animefire = AnimeFireClient()


# ==================== FASTAPI APP ====================

app = FastAPI(title="FunAnim API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve static files from web/
app.mount("/", StaticFiles(directory="web", html=True), name="static")


@app.on_event("shutdown")
async def shutdown_event():
    await animefire.close()


@app.get("/animefire/popular")
async def animefire_popular(page: int = 1):
    """Get popular anime from AnimeFire"""
    try:
        items = await animefire.get_popular(page)
        return {"animes": items, "source": "animefire"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/animefire/search")
async def animefire_search(q: str, limit: int = 24):
    """Search anime from AnimeFire"""
    try:
        items = await animefire.search(q, limit)
        return {"animes": items, "source": "animefire"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/animefire/details/{slug}")
async def animefire_details(slug: str):
    """Get anime details from AnimeFire"""
    try:
        data = await animefire.get_anime_details(slug)
        if data is None:
            raise HTTPException(status_code=404, detail="Anime not found")
        return {"anime": data, "source": "animefire"}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/animefire/streams/{slug}/{episode}")
async def animefire_streams(slug: str, episode: str):
    """Get episode stream URLs from AnimeFire"""
    try:
        streams = await animefire.get_episode_streams(slug, episode)
        return {"streams": streams, "source": "animefire"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", "8000"))
    uvicorn.run(app, host="0.0.0.0", port=port)
