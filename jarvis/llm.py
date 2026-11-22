"""Bepul AI modellar bilan ishlash: bir nechta provayder, avtomatik zaxiraga o'tish, osilib qolmaslik."""
from __future__ import annotations

import asyncio
import base64
import copy
import json
import logging
import mimetypes
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import openai
from openai import AsyncOpenAI

from . import settings

log = logging.getLogger("jarvis.llm")

# Standart bepul modellar (2026-11 holatiga ko'ra). Har bir modelning bepul limiti alohida —
# biri tugasa, navbatdagisiga o'tiladi. Integratsiyalar sahifasida birinchi modelni o'zgartirish mumkin.
CATALOG: dict[str, dict[str, Any]] = {
    "gemini": {
        "title": "Google Gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        # 2026-11-18 o'lchovi (bepul kalit): 3-flash-preview 1.6 s, 3.5-flash-lite 0.9 s ishladi;
        # 3.8/3.7/3.5-flash ko'pincha 503 (band), 3.6-flash javobsiz, 2.5-flash yangi foydalanuvchilarga yopiq.
        "models": ["gemini-3-flash-preview", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite",
                   "gemini-3.8-flash", "gemini-3.5-flash", "gemini-3.7-flash"],
        "fast_models": ["gemini-3.5-flash-lite", "gemini-3-flash-preview", "gemini-3.1-flash-lite"],
        "vision_model": "gemini-3-flash-preview",
        "audio_model": "gemini-3.5-flash-lite",
        "extra": {"reasoning_effort": "low"},
        "fast_extra": {"reasoning_effort": "low"},
    },
    "groq": {
        "title": "Groq",
        "base_url": "https://api.groq.com/openai/v1",
        "models": ["openai/gpt-oss-120b", "qwen/qwen3.8-27b", "openai/gpt-oss-20b"],
        "fast_models": ["openai/gpt-oss-20b", "qwen/qwen3.8-27b"],
        "vision_model": "",
        "audio_model": "whisper-large-v3-turbo",
        "extra": {},
        "fast_extra": {},
    },
    "cloudflare": {
        "title": "Cloudflare Workers AI",
        "base_url": "https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1",
        "models": ["@cf/openai/gpt-oss-120b", "@cf/qwen/qwen3.8-27b", "@cf/zai-org/glm-4.7-flash",
                   "@cf/meta/llama-4-scout-17b-16e-instruct"],
        "fast_models": ["@cf/zai-org/glm-4.7-flash", "@cf/google/gemma-4-26b-a4b-it"],
        "vision_model": "@cf/meta/llama-4-scout-17b-16e-instruct",
        "audio_model": "@cf/openai/whisper-large-v3-turbo",
        "extra": {},
        "fast_extra": {},
    },
    "nvidia": {
        "title": "NVIDIA NIM",
        "base_url": "https://integrate.api.nvidia.com/v1",
        "models": ["openai/gpt-oss-120b", "moonshotai/kimi-k2-instruct", "deepseek-ai/deepseek-v4-flash",
                   "qwen/qwen3-next-80b-a3b-instruct"],
        "fast_models": ["qwen/qwen3-next-80b-a3b-instruct", "openai/gpt-oss-120b"],
        "vision_model": "",
        "audio_model": "",
        "extra": {},
        "fast_extra": {},
        # NVIDIA bepul API shartlari: faqat sinov uchun, mijozlarga xizmatda (production) ishlatilmaydi.
        "production": False,
    },
    "mistral": {
        "title": "Mistral",
        "base_url": "https://api.mistral.ai/v1",
        "models": ["mistral-medium-latest", "mistral-large-latest", "mistral-small-latest"],
        "fast_models": ["mistral-small-latest", "ministral-8b-latest"],
        "vision_model": "mistral-small-latest",
        "audio_model": "",
        "extra": {},
        "fast_extra": {},
        # Bepul «Experiment» rejasida so'rovlar AI o'rgatishga ishlatiladi — mijozlar suhbatiga yuborilmaydi.
        "production": False,
    },
    "openrouter": {
        "title": "OpenRouter",
        "base_url": "https://openrouter.ai/api/v1",
        "models": ["google/gemma-4-31b-it:free", "nvidia/nemotron-3-ultra-550b-a55b:free", "openrouter/free"],
        "fast_models": ["google/gemma-4-26b-a4b-it:free", "google/gemma-4-31b-it:free", "openrouter/free"],
        "vision_model": "nvidia/nemotron-3.5-super-vl:free",
        "audio_model": "",
        "extra": {},
        "fast_extra": {},
    },
    "ollama": {
        "title": "Ollama (internetsiz)",
        "base_url": "http://localhost:11434/v1",
        "models": ["qwen2.5:7b"],
        "fast_models": ["qwen2.5:3b", "qwen2.5:7b"],
        "vision_model": "",
        "audio_model": "",
        "extra": {},
        "fast_extra": {},
    },
}
# Boshqa modeldan kelgan tarixni Gemini 3 qabul qilishi uchun hujjatlashtirilgan "imzo" o'rnini bosuvchi qiymat.
DUMMY_SIGNATURE = "skip_thought_signature_validator"

FIRST_TOKEN_TIMEOUT = 30.0   # birinchi javob bo'lagi shu vaqtda kelmasa — keyingi provayder
CHUNK_IDLE_TIMEOUT = 60.0    # oqim o'rtasida jimlik
TOTAL_TIMEOUT = 240.0


@dataclass
class Provider:
    name: str
    title: str
    base_url: str
    api_key: str
    model: str
    vision_model: str
    extra: dict[str, Any]
    production: bool = True  # mijozlarga xizmat (AI sotuvchi) uchun ruxsat etilganmi


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str
    extra: dict[str, Any] = field(default_factory=dict)

    def parsed_args(self) -> dict[str, Any]:
        raw = (self.arguments or "").strip()
        if not raw:
            return {}
        try:
            value = json.loads(raw)
            return value if isinstance(value, dict) else {"value": value}
        except json.JSONDecodeError:
            # ba'zi modellar oxirgi qavsni unutadi
            for fix in (raw + "}", raw + '"}', raw.rstrip(",") + "}"):
                try:
                    return json.loads(fix)
                except json.JSONDecodeError:
                    continue
            raise


@dataclass
class ChatResult:
    text: str
    tool_calls: list[ToolCall]
    provider: str
    model: str
    finish_reason: str | None = None


class AllProvidersFailed(Exception):
    pass


class NoProviderConfigured(Exception):
    pass


class _Retry(Exception):
    def __init__(self, reason: str, cooldown: float, user_hint: str = "", whole_provider: bool = False):
        super().__init__(reason)
        self.reason = reason
        self.cooldown = cooldown
        self.user_hint = user_hint
        self.whole_provider = whole_provider


class Router:
    def __init__(self) -> None:
        self._clients: dict[tuple[str, str], AsyncOpenAI] = {}
        self._cooldown: dict[str, float] = {}
        self._ollama_ok: tuple[float, bool] = (0.0, False)
        self._last_good: dict[tuple[str, bool], str] = {}  # (provayder, tez?) → oxirgi ishlagan model
        self.last_used: str = ""
        self.last_error: dict[str, str] = {}

    # ---------- sozlash ----------
    def _client(self, p: Provider) -> AsyncOpenAI:
        key = (p.base_url, p.api_key)
        if key not in self._clients:
            self._clients[key] = AsyncOpenAI(
                base_url=p.base_url, api_key=p.api_key or "none", max_retries=0, timeout=TOTAL_TIMEOUT,
            )
        return self._clients[key]

    async def _ollama_available(self, base_url: str) -> bool:
        checked, ok = self._ollama_ok
        if time.monotonic() - checked < 60:
            return ok
        try:
            async with httpx.AsyncClient(timeout=1.5) as c:
                r = await c.get(base_url.rstrip("/") + "/models")
                ok = r.status_code == 200
        except httpx.HTTPError:
            ok = False
        self._ollama_ok = (time.monotonic(), ok)
        return ok

    async def providers(self, fast: bool = False) -> list[Provider]:
        """Navbat bo'yicha (provayder, model) nomzodlari. Kaliti yo'qlar o'tkazib yuboriladi."""
        cfg = settings.get("llm") or {}
        order = cfg.get("order") or list(CATALOG)
        out: list[Provider] = []
        for name in order:
            cat = CATALOG.get(name)
            if not cat:
                continue
            user = cfg.get(name) or {}
            key = (user.get("api_key") or "").strip()
            base = (user.get("base_url") or cat["base_url"]).strip()
            if "{account_id}" in base:
                account = (user.get("account_id") or "").strip()
                if not account:
                    continue
                base = base.replace("{account_id}", account)
            if name == "ollama":
                if not (user.get("enabled", False) and await self._ollama_available(base)):
                    continue
                key = "ollama"
            elif not key:
                continue
            preferred = (user.get("fast_model") if fast else user.get("model")) or ""
            models = list(cat["fast_models"] if fast else cat["models"])
            # Oxirgi muvaffaqiyatli model birinchi (band modellarni qayta-qayta sinab vaqt yo'qotmaslik uchun),
            # foydalanuvchi o'zi tanlagan model esa undan ham oldin.
            for first in (self._last_good.get((name, fast)), preferred):
                if first:
                    models = [first] + [m for m in models if m != first]
            for model in models:
                out.append(Provider(
                    name=name, title=cat["title"], base_url=base, api_key=key, model=model,
                    vision_model=user.get("vision_model") or cat.get("vision_model", ""),
                    extra=dict(cat["fast_extra"] if fast else cat["extra"]),
                    production=cat.get("production", True),
                ))
        return out

    def _cool_key(self, p: Provider) -> str:
        return f"{p.name}:{p.model}"

    def _cooling_until(self, p: Provider) -> float:
        return max(self._cooldown.get(p.name, 0.0), self._cooldown.get(self._cool_key(p), 0.0))

    async def status(self) -> dict[str, Any]:
        provs = await self.providers()
        now = time.monotonic()
        return {
            "active": [p.title + " · " + p.model for p in provs],
            "cooling": {k: int(v - now) for k, v in self._cooldown.items() if v > now},
            "last_used": self.last_used,
            "errors": self.last_error,
        }

    # ---------- asosiy chaqiruv ----------
    async def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        on_text: Callable[[str], Awaitable[None]] | None = None,
        on_reset: Callable[[str], Awaitable[None]] | None = None,
        fast: bool = False,
        temperature: float | None = None,
        purpose: str = "jarvis",
        first_token_timeout: float | None = None,  # telefon suhbati: model shu vaqtda boshlamasa — keyingisi
        spread: bool = False,  # jamoa agentlari: asosiy provayder limitini Jarvisga qoldirib, avval boshqalarini ishlatish
    ) -> ChatResult:
        from .usage import purpose_var

        purpose_var.set("ofis" if spread and purpose == "jarvis" else purpose)
        provs = await self.providers(fast=fast)
        if spread and provs:
            head = provs[0].name
            provs = [p for p in provs if p.name != head] + [p for p in provs if p.name == head]
        if purpose == "seller":  # mijozlar bilan suhbat — faqat shartlari ruxsat bergan provayderlar
            provs = [p for p in provs if p.production]
        if not provs:
            raise NoProviderConfigured(
                "Hech qanday bepul AI ulanmagan. Integratsiyalar sahifasida Gemini yoki Groq kalitini kiriting.")
        now = time.monotonic()
        ready = [p for p in provs if self._cooling_until(p) <= now]
        if not ready:  # hammasi dam olyapti — eng tez bo'shaydiganini kutamiz (ko'pi bilan 20 s)
            soonest = min(provs, key=self._cooling_until)
            wait = min(20.0, max(0.0, self._cooling_until(soonest) - now))
            await asyncio.sleep(wait)
            ready = [soonest]
        errors: list[str] = []
        for p in ready:
            if self._cooling_until(p) > time.monotonic():
                continue  # shu so'rov davomida o'chgan (masalan, kalit noto'g'ri)
            emitted = False

            async def _on_text(t: str) -> None:
                nonlocal emitted
                emitted = True
                if on_text:
                    await on_text(t)

            try:
                result = await self._stream_once(p, messages, tools, _on_text, temperature, first_token_timeout)
                self._last_good[(p.name, fast)] = p.model
                self.last_used = f"{p.title} · {p.model}"
                self.last_error.pop(p.name, None)
                return result
            except _Retry as exc:
                until = time.monotonic() + exc.cooldown
                if exc.whole_provider:
                    self._cooldown[p.name] = until
                else:
                    self._cooldown[self._cool_key(p)] = until
                self.last_error[p.name] = f"{p.model}: {exc.user_hint or exc.reason}"
                errors.append(f"{p.title} {p.model}: {exc.user_hint or exc.reason}")
                log.warning("%s %s ishlamadi: %s", p.name, p.model, exc.reason)
                if emitted and on_reset:
                    await on_reset(f"{p.title} uzilib qoldi, boshqa modelga o'tilmoqda…")
        raise AllProvidersFailed("; ".join(errors[-4:]) or "Barcha modellar band.")

    async def race(self, messages: list[dict[str, Any]], temperature: float | None = None, hedge: float = 2.0,
                   total: float = 12.0, purpose: str = "seller") -> ChatResult:
        """Telefon suhbati uchun eng tez javob: birinchi model `hedge` soniyada javob bermasa (yoki xato bersa),
        keyingisi ham parallel ishga tushadi — qaysi biri birinchi javob bersa, o'sha olinadi."""
        from .usage import purpose_var

        purpose_var.set("telefon" if purpose == "seller" else purpose)
        provs = await self.providers(fast=True)
        if purpose == "seller":
            provs = [p for p in provs if p.production]
        now = time.monotonic()
        provs = [p for p in provs if self._cooling_until(p) <= now] or provs[:1]
        if not provs:
            raise NoProviderConfigured("Hech qanday bepul AI ulanmagan.")
        pending: dict[asyncio.Task, Provider] = {}
        errors: list[str] = []
        idx = 0

        def launch() -> None:
            nonlocal idx
            p = provs[idx]
            idx += 1
            pending[asyncio.create_task(self._stream_once(p, messages, None, _noop, temperature, 6))] = p

        started = time.monotonic()
        launch()
        try:
            while pending and time.monotonic() - started < total:
                done, _ = await asyncio.wait(set(pending), timeout=hedge, return_when=asyncio.FIRST_COMPLETED)
                for t in done:
                    p = pending.pop(t)
                    try:
                        res = t.result()
                    except _Retry as exc:
                        self._cooldown[self._cool_key(p) if not exc.whole_provider else p.name] = \
                            time.monotonic() + exc.cooldown
                        errors.append(f"{p.model}: {exc.reason}")
                        log.warning("%s %s ishlamadi: %s", p.name, p.model, exc.reason)
                        continue
                    except Exception as exc:  # noqa: BLE001
                        errors.append(f"{p.model}: {exc}")
                        continue
                    if (res.text or "").strip():
                        self.last_used = f"{p.title} · {p.model}"
                        return res
                if idx < len(provs) and (not done or not pending):  # sekin yoki xato — keyingisi ham ishga
                    launch()
                elif not pending:
                    break
        finally:
            for t in pending:
                t.cancel()
        raise AllProvidersFailed("; ".join(errors[-4:]) or "Javob kelmadi.")

    def _prepare(self, p: Provider, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Provayderga mos xabarlar: begona maydonlarni olib tashlash."""
        out = []
        for m in messages:
            m = dict(m)
            if m.get("tool_calls"):
                calls = []
                for c in m["tool_calls"]:
                    c = copy.deepcopy(c)
                    if p.name != "gemini":
                        c.pop("extra_content", None)
                    elif not c.get("extra_content"):
                        c["extra_content"] = {"google": {"thought_signature": DUMMY_SIGNATURE}}
                    calls.append(c)
                m["tool_calls"] = calls
                if not m.get("content"):
                    m["content"] = None if p.name != "ollama" else ""
            out.append(m)
        return out

    async def _stream_once(
        self, p: Provider, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None,
        on_text: Callable[[str], Awaitable[None]], temperature: float | None,
        first_token_timeout: float | None = None,
    ) -> ChatResult:
        ftt = first_token_timeout or FIRST_TOKEN_TIMEOUT
        client = self._client(p)
        kwargs: dict[str, Any] = {"model": p.model, "messages": self._prepare(p, messages), "stream": True}
        if p.name != "ollama":
            kwargs["stream_options"] = {"include_usage": True}  # oxirgi bo'lakda token soni (hisoblagich uchun)
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        if temperature is not None:
            kwargs["temperature"] = temperature
        extra = dict(p.extra)
        if "reasoning_effort" in extra:
            kwargs["reasoning_effort"] = extra.pop("reasoning_effort")
        if extra:
            kwargs["extra_body"] = extra
        started = time.monotonic()
        try:
            stream = await asyncio.wait_for(client.chat.completions.create(**kwargs), timeout=ftt)
        except asyncio.TimeoutError:
            raise _Retry("javob kelmadi (timeout)", 30, "javob bermadi") from None
        except openai.APIError as exc:
            raise self._classify(exc) from exc
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise _Retry(f"ulanib bo'lmadi: {type(exc).__name__}: {exc}", 15, "ulanib bo'lmadi") from exc

        text_parts: list[str] = []
        calls: dict[int, dict[str, Any]] = {}
        order: list[int] = []
        finish: str | None = None
        usage_info: Any = None
        iterator = stream.__aiter__()
        first = True
        try:
            while True:
                timeout = ftt if first else CHUNK_IDLE_TIMEOUT
                if time.monotonic() - started > TOTAL_TIMEOUT:
                    raise _Retry("juda uzoq javob", 10, "juda sekin")
                try:
                    chunk = await asyncio.wait_for(iterator.__anext__(), timeout=timeout)
                except StopAsyncIteration:
                    break
                first = False
                if getattr(chunk, "usage", None):
                    usage_info = chunk.usage
                elif (getattr(chunk, "model_extra", None) or {}).get("x_groq", {}).get("usage"):
                    usage_info = chunk.model_extra["x_groq"]["usage"]
                if not chunk.choices:
                    continue
                choice = chunk.choices[0]
                delta = choice.delta
                if choice.finish_reason:
                    finish = choice.finish_reason
                if delta is None:
                    continue
                if delta.content:
                    text_parts.append(delta.content)
                    await on_text(delta.content)
                for tc in delta.tool_calls or []:
                    idx = tc.index if tc.index is not None else len(order)
                    entry = calls.get(idx)
                    if entry is not None and tc.id and entry["id"] and tc.id != entry["id"]:
                        idx = max(calls) + 1 if calls else 0
                        entry = None
                    if entry is None:
                        entry = {"id": tc.id or "", "name": "", "arguments": "", "extra": {}}
                        calls[idx] = entry
                        order.append(idx)
                    if tc.id and not entry["id"]:
                        entry["id"] = tc.id
                    if tc.function:
                        if tc.function.name:
                            entry["name"] += tc.function.name if not entry["name"].endswith(tc.function.name) else ""
                        if tc.function.arguments:
                            entry["arguments"] += tc.function.arguments
                    extra = getattr(tc, "model_extra", None) or {}
                    if extra.get("extra_content"):
                        entry["extra"]["extra_content"] = extra["extra_content"]
        except asyncio.TimeoutError:
            raise _Retry("oqim to'xtab qoldi", 30, "javob o'rtada to'xtadi") from None
        except openai.APIError as exc:
            raise self._classify(exc) from exc
        except _Retry:
            raise
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 — tarmoq kutubxonasining istalgan uzilishi
            raise _Retry(f"aloqa uzildi: {type(exc).__name__}: {exc}", 15, "internet aloqasi uzildi") from exc
        finally:
            try:
                await stream.close()
            except Exception:  # noqa: BLE001
                pass

        tool_calls = []
        for n, idx in enumerate(order):
            c = calls[idx]
            if not c["name"]:
                continue
            tool_calls.append(ToolCall(id=c["id"] or f"call_{int(time.time() * 1000)}_{n}", name=c["name"],
                                       arguments=c["arguments"], extra=c["extra"]))
        text = "".join(text_parts)
        if not text.strip() and not tool_calls:
            raise _Retry("bo'sh javob", 5, "bo'sh javob qaytardi")
        from . import usage as _usage

        _usage.record(p.name, p.model, usage_info,
                      est_in=len(json.dumps(kwargs["messages"], ensure_ascii=False, default=str)) // 4
                      + (len(json.dumps(tools)) // 4 if tools else 0),
                      est_out=(len(text) + sum(len(c.arguments or "") for c in tool_calls)) // 4)
        return ChatResult(text=text, tool_calls=tool_calls, provider=p.title, model=p.model, finish_reason=finish)

    @staticmethod
    def _classify(exc: openai.APIError) -> _Retry:
        status = getattr(exc, "status_code", None)
        body = str(getattr(exc, "message", "") or exc)[:300]
        if isinstance(exc, openai.RateLimitError) or status == 429:
            retry_after = 60.0
            try:
                header = exc.response.headers.get("retry-after")  # type: ignore[union-attr]
                if header:
                    retry_after = min(float(header), 600.0)
            except Exception:  # noqa: BLE001
                pass
            return _Retry(f"limit: {body}", retry_after, "bepul limit tugadi, keyinroq tiklanadi")
        if status in (401, 403):
            return _Retry(f"kalit: {body}", 600, "API kalit noto'g'ri yoki ruxsat yo'q", whole_provider=True)
        if status == 404:
            return _Retry(f"model topilmadi: {body}", 3600, "bu model mavjud emas")
        if status == 413:
            return _Retry(f"so'rov juda katta: {body}", 60, "bepul limit uchun so'rov juda katta")
        if status == 400:
            return _Retry(f"so'rov rad etildi: {body}", 5, "so'rovni qabul qilmadi")
        if isinstance(exc, (openai.APIConnectionError, openai.APITimeoutError)):
            return _Retry(f"aloqa: {body}", 15, "aloqa yo'q")
        if status == 503:  # model band (bepul rejimda tez-tez) — uzoqroq dam beramiz
            return _Retry(f"band (503): {body}", 120, "model hozir band")
        return _Retry(f"server xatosi {status}: {body}", 30, "server vaqtincha ishlamayapti")

    async def probe(self, p: Provider) -> str:
        """Bitta provayder/modelni tekshirish (Integratsiyalar → Tekshirish)."""
        try:
            res = await self._stream_once(p, [{"role": "user", "content": "Reply with one word: Salom"}],
                                          None, _noop, None)
        except _Retry as exc:
            raise RuntimeError(exc.user_hint or exc.reason) from None
        self._cooldown.pop(p.name, None)
        self._cooldown.pop(self._cool_key(p), None)
        return res.text

    # ---------- rasm tahlili ----------
    async def describe_image(self, path: str, question: str) -> str:
        return await self.vision([path], question)

    async def vision(self, paths: list[str], question: str) -> str:
        """Bir yoki bir nechta rasm (masalan, video kadrlari) + savol → rasm ko'ra oladigan bepul modelga."""
        parts: list[dict[str, Any]] = [{"type": "text", "text": question}]
        for path in paths:
            p = Path(path)
            mime = mimetypes.guess_type(p.name)[0] or "image/png"
            parts.append({"type": "image_url",
                          "image_url": {"url": f"data:{mime};base64,{base64.b64encode(p.read_bytes()).decode()}"}})
        msg = [{"role": "user", "content": parts}]
        from .usage import purpose_var

        purpose_var.set("rasm/video")
        errors: list[str] = []
        tried: set[tuple[str, str]] = set()
        for prov in await self.providers():
            # Gemini'ning barcha modellari rasm ko'radi va har birining bepul limiti alohida —
            # biri "limit tugadi" desa, keyingisi bilan urinamiz
            cands = [prov.vision_model] + ([prov.model] if prov.name == "gemini" else [])
            for vm in cands:
                if not vm or (prov.name, vm) in tried:
                    continue
                tried.add((prov.name, vm))
                vp = Provider(prov.name, prov.title, prov.base_url, prov.api_key, vm, vm, {})
                try:
                    res = await self._stream_once(vp, msg, None, _noop, None)
                    return res.text
                except _Retry as exc:
                    hint = f"{prov.title}: {exc.user_hint or exc.reason}"
                    if hint not in errors:
                        errors.append(hint)
        raise AllProvidersFailed("Rasmni ko'ra oladigan bepul model topilmadi. " + "; ".join(errors))

    # ---------- ovozli xabarni matnga aylantirish ----------
    async def transcribe(self, path: str) -> str:
        """Ovozli xabar (ogg/mp3/wav) → matn. Avval Groq Whisper, keyin Cloudflare Whisper, keyin Gemini."""
        p = Path(path)
        errors: list[str] = []
        cfg = settings.get("llm") or {}
        groq_key = (cfg.get("groq") or {}).get("api_key", "").strip()
        if groq_key:
            try:
                client = self._client(Provider("groq", "Groq", CATALOG["groq"]["base_url"], groq_key, "", "", {}))
                with p.open("rb") as fh:
                    res = await asyncio.wait_for(client.audio.transcriptions.create(
                        model=CATALOG["groq"]["audio_model"], file=(p.name, fh.read())), timeout=90)
                return (res.text or "").strip()
            except Exception as exc:  # noqa: BLE001
                errors.append(f"Groq: {exc}")
        cf = cfg.get("cloudflare") or {}
        cf_key, cf_acc = (cf.get("api_key") or "").strip(), (cf.get("account_id") or "").strip()
        if cf_key and cf_acc:  # bepul Whisper (kuniga ~200 daqiqa), so'rovlar AI o'rgatishga ishlatilmaydi
            try:
                url = (f"https://api.cloudflare.com/client/v4/accounts/{cf_acc}/ai/run/"
                       f"{CATALOG['cloudflare']['audio_model']}")
                body = {"audio": base64.b64encode(p.read_bytes()).decode(), "task": "transcribe",
                        "vad_filter": True}
                async with httpx.AsyncClient(timeout=60) as c:
                    r = await c.post(url, json=body, headers={"Authorization": f"Bearer {cf_key}"})
                data = r.json() if r.content else {}
                if r.status_code != 200 or not data.get("success", True):
                    raise RuntimeError(f"HTTP {r.status_code}: {str(data.get('errors') or r.text)[:160]}")
                res = data.get("result", data)
                return (res.get("text") or "").strip()
            except Exception as exc:  # noqa: BLE001
                errors.append(f"Cloudflare: {exc}")
        gemini_key = (cfg.get("gemini") or {}).get("api_key", "").strip()
        if gemini_key:
            mp3 = p.with_suffix(".mp3")
            if p.suffix.lower() not in (".mp3", ".wav"):
                proc = await asyncio.create_subprocess_exec(
                    "ffmpeg", "-y", "-loglevel", "error", "-i", str(p), "-ac", "1", "-ar", "16000", str(mp3),
                    stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
                await asyncio.wait_for(proc.wait(), timeout=60)
            else:
                mp3 = p
            data = base64.b64encode(mp3.read_bytes()).decode()
            fmt = "wav" if mp3.suffix.lower() == ".wav" else "mp3"
            msg = [{"role": "user", "content": [
                {"type": "text", "text": "Transcribe this voice message exactly in its original language "
                                         "(Uzbek in Latin script, Russian in Cyrillic). Output only the text."},
                {"type": "input_audio", "input_audio": {"data": data, "format": fmt}},
            ]}]
            prov = Provider("gemini", "Gemini", CATALOG["gemini"]["base_url"], gemini_key,
                            CATALOG["gemini"]["audio_model"], "", {})
            try:
                res = await self._stream_once(prov, msg, None, _noop, 0.0)
                return res.text.strip()
            except _Retry as exc:
                errors.append(f"Gemini: {exc.user_hint or exc.reason}")
        raise AllProvidersFailed("Ovozni matnga aylantirib bo'lmadi. " + "; ".join(errors))


async def _noop(_: str) -> None:
    return None


router = Router()


def assistant_message(result: ChatResult) -> dict[str, Any]:
    msg: dict[str, Any] = {"role": "assistant", "content": result.text or None}
    if result.tool_calls:
        msg["tool_calls"] = []
        for c in result.tool_calls:
            item: dict[str, Any] = {"id": c.id, "type": "function",
                                    "function": {"name": c.name, "arguments": c.arguments or "{}"}}
            item.update(c.extra)
            msg["tool_calls"].append(item)
    return msg
