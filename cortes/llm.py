"""LLM grátis para os passos criativos (substitui a sessão do Claude nos agendamentos).

Ordem: Gemini (free tier, GEMINI_API_KEY) nos modelos de GEMINI_MODELS; se todos falharem e houver
GROQ_API_KEY, Groq (só texto). Sem SDK: REST puro com requests. Nunca usa a API do Claude.

    from llm import ask_json
    data = ask_json(system, user, images=["a.jpg"])   # devolve dict/list já parseado
"""
from __future__ import annotations
import base64, json, os, re, time
from pathlib import Path
import requests

GEMINI_MODELS = [m for m in os.environ.get(
    "GEMINI_MODELS", "gemini-3.6-flash,gemini-3.5-flash,gemini-3-flash-preview,gemini-3.8-flash,gemini-3.7-flash,gemini-flash-latest,"
    "gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-flash-lite-latest").split(",") if m]
GROQ_MODEL = os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile")
USAGE_LOG = Path(__file__).with_name("data") / "llm_usage.jsonl"


class LLMError(RuntimeError):
    pass


_EXHAUSTED: set[str] = set()
_COOLING: dict[str, float] = {}


def _key(name: str) -> str:
    v = os.environ.get(name, "").strip()
    if not v:
        env = Path(__file__).with_name(".env")
        if env.exists():
            for line in env.read_text().splitlines():
                if line.startswith(name + "="):
                    v = line.split("=", 1)[1].strip()
    return v


def _log(**kw):
    try:
        USAGE_LOG.parent.mkdir(parents=True, exist_ok=True)
        kw["at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        with USAGE_LOG.open("a") as f:
            f.write(json.dumps(kw) + "\n")
    except Exception:
        pass


def _gemini(model: str, system: str, user: str, images: list[str], json_mode: bool, temperature: float) -> str:
    key = _key("GEMINI_API_KEY")
    if not key:
        raise LLMError("GEMINI_API_KEY missing")
    parts: list[dict] = [{"text": user}]
    for img in images:
        if str(img).startswith("http"):
            parts.append({"file_data": {"file_uri": str(img)}}); continue
        ext = str(img).lower().rsplit(".", 1)[-1]
        mime = {"png": "image/png", "mp3": "audio/mp3", "wav": "audio/wav", "m4a": "audio/aac"}.get(ext, "image/jpeg")
        parts.append({"inline_data": {"mime_type": mime, "data": base64.b64encode(Path(img).read_bytes()).decode()}})
    body = {
        "system_instruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {"temperature": temperature, "maxOutputTokens": 32768,
                             **({"responseMimeType": "application/json"} if json_mode else {})},
    }
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    r = requests.post(url, params={"key": key}, json=body, timeout=240)
    if r.status_code == 404 or (r.status_code == 429 and ("PerDay" in r.text or '"quotaValue": "0"' in r.text)):
        _EXHAUSTED.add(model)              # sem cota grátis hoje (ou modelo retirado): não tenta mais nesta rodada
        raise LLMError(f"{model} unavailable today ({r.status_code})")
    if r.status_code in (429, 500, 502, 503, 504):
        _COOLING[model] = time.time() + 600    # ocupado / limite por minuto: tenta o próximo modelo já
        raise LLMError(f"{model} busy ({r.status_code})")
    if r.status_code != 200:
        raise LLMError(f"{model} HTTP {r.status_code}: {r.text[:300]}")
    d = r.json()
    try:
        text = "".join(p.get("text", "") for p in d["candidates"][0]["content"]["parts"])
    except (KeyError, IndexError):
        raise LLMError(f"{model} empty answer: {json.dumps(d)[:300]}")
    if not text.strip():
        raise LLMError(f"{model} empty text")
    _log(provider="gemini", model=model, usage=d.get("usageMetadata", {}))
    return text


def _groq(system: str, user: str, json_mode: bool, temperature: float) -> str:
    key = _key("GROQ_API_KEY")
    if not key:
        raise LLMError("GROQ_API_KEY missing")
    body = {"model": GROQ_MODEL, "temperature": temperature,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            **({"response_format": {"type": "json_object"}} if json_mode else {})}
    r = requests.post("https://api.groq.com/openai/v1/chat/completions", json=body, timeout=300,
                      headers={"Authorization": f"Bearer {key}"})
    if r.status_code != 200:
        raise LLMError(f"groq HTTP {r.status_code}: {r.text[:300]}")
    d = r.json()
    _log(provider="groq", model=GROQ_MODEL, usage=d.get("usage", {}))
    return d["choices"][0]["message"]["content"]


def ask(system: str, user: str, images: list[str] | None = None, json_mode: bool = False,
        temperature: float = 0.8, forte: bool = False) -> str:
    """forte=True: só os modelos completos (os "lite" erram ao olhar imagem e ouvir áudio); sem cota neles, levanta LLMError."""
    errors = []
    modelos = [x for x in GEMINI_MODELS if not (forte and "lite" in x)]
    for wave in range(3):
        for m in [x for x in modelos if x not in _EXHAUSTED]:
            if _COOLING.get(m, 0) > time.time():
                continue
            try:
                return _gemini(m, system, user, images or [], json_mode, temperature)
            except LLMError as e:
                errors.append(str(e))
            except requests.RequestException as e:
                _COOLING[m] = time.time() + 120
                errors.append(f"{m} network: {e}")
        if all(x in _EXHAUSTED for x in modelos):
            break
        if any(x not in _EXHAUSTED and _COOLING.get(x, 0) <= time.time() for x in modelos):
            continue
        time.sleep(30)                     # todos ocupados: espera um pouco e tenta de novo
        _COOLING.clear()
    if not images and not forte:
        try:
            return _groq(system, user, json_mode, temperature)
        except LLMError as e:
            errors.append(str(e))
    raise LLMError(" | ".join(errors))


def parse_json(text: str):
    t = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", t, re.S)
    if m:
        t = m.group(1).strip()
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        s = min([i for i in (t.find("{"), t.find("[")) if i >= 0], default=-1)
        e = max(t.rfind("}"), t.rfind("]"))
        if s >= 0 and e > s:
            return json.loads(t[s:e + 1])
        raise


def ask_json(system: str, user: str, images: list[str] | None = None, temperature: float = 0.8, forte: bool = False):
    last = None
    for _ in range(2):
        txt = ask(system, user, images, json_mode=True, temperature=temperature, forte=forte)
        try:
            return parse_json(txt)
        except (json.JSONDecodeError, ValueError) as e:
            last = e
            user += "\n\nYour previous answer was not valid JSON. Answer with ONLY the JSON."
    raise LLMError(f"invalid JSON: {last}")


if __name__ == "__main__":
    print(ask("You are terse.", "Say OK."))
