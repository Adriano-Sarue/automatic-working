"""Conectores de IA (Claude, ChatGPT, Gemini, Groq, DeepSeek, OpenRouter, local)
e o roteador com fallback automático."""
import base64
import re
import time

import requests

from . import config, storage

TIMEOUT = 120
_sleep = time.sleep   # indireção: testes aceleram só as esperas de reenvio


class LLMError(Exception):
    """kind: auth | rate | server | network | bad_request | vision | paid | limit | quota"""

    def __init__(self, kind, message, retryable=False):
        super().__init__(message)
        self.kind = kind
        self.retryable = retryable


class AllProvidersFailed(Exception):
    def __init__(self, failures):
        self.failures = failures  # [(provider_id, kind, message)]
        msg = "; ".join(f"{p}: {m}" for p, _, m in failures) or "Nenhuma IA configurada."
        super().__init__(msg)


def _scrub(text: str, key: str) -> str:
    text = str(text)
    if key:
        text = text.replace(key, "***")
    return re.sub(r"(AIza[0-9A-Za-z_\-]{10,}|sk-[0-9A-Za-z_\-]{10,}|gsk_[0-9A-Za-z]{10,})", "***", text)[:400]


def supports_vision(pid: str, pcfg: dict) -> bool:
    v = pcfg.get("vision", "auto")
    if v == "yes":
        return True
    if v == "no":
        return False
    model = pcfg.get("model", "").lower()
    if pid in ("claude", "gemini", "openai"):
        return True
    if pid == "deepseek":
        return False
    if pid == "groq":
        return "llama-4" in model or "vision" in model
    if pid == "openrouter":
        return not model.startswith("deepseek/") and "llama-3.3" not in model
    if pid == "local":
        return any(k in model for k in ("llava", "vision", "minicpm-v", "qwen2-vl", "qwen2.5vl", "qwen2.5-vl", "gemma3", "moondream", "bakllava", "llama4"))
    return False


def _b64(img: bytes) -> str:
    return base64.b64encode(img).decode()


def _mime(img: bytes) -> str:
    if img[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    return "image/png"


def _raise_http(resp, key):
    code = resp.status_code
    try:
        j = resp.json()
        detail = j.get("error", j) if isinstance(j, dict) else j
        if isinstance(detail, dict):
            detail = detail.get("message") or detail
    except ValueError:
        detail = resp.text
    msg = f"HTTP {code}: {_scrub(detail, key)}"
    if code in (401, 403):
        raise LLMError("auth", "Chave de API recusada. " + msg)
    if code == 402:
        raise LLMError("quota", "Saldo/crédito insuficiente. " + msg)
    if code == 429:
        ra = resp.headers.get("retry-after")
        e = LLMError("rate", "Limite de uso da IA atingido. " + msg, retryable=True)
        try:
            e.retry_after = float(ra) if ra else None
        except ValueError:
            e.retry_after = None
        raise e
    if code >= 500:
        raise LLMError("server", "Erro no servidor da IA. " + msg, retryable=True)
    if code in (400, 404) and re.search(r"model|modelo", str(detail), re.I) and re.search(
            r"not found|does not exist|no longer available|not supported|unavailable|deprecated|decommission|invalid model|is not a valid|text classification", str(detail), re.I):
        raise LLMError("model", "O modelo escolhido não está disponível para você. " + msg)
    raise LLMError("bad_request", msg)


def _post(url, headers, payload, key, timeout=None):
    try:
        r = requests.post(url, headers=headers, json=payload, timeout=timeout or TIMEOUT)
    except requests.exceptions.Timeout:
        raise LLMError("network", "Tempo esgotado ao falar com a IA.", retryable=True)
    except requests.exceptions.RequestException as e:
        raise LLMError("network", "Falha de conexão: " + _scrub(e, key), retryable=True)
    if r.status_code >= 400:
        _raise_http(r, key)
    try:
        return r.json()
    except ValueError:
        raise LLMError("server", "Resposta inválida da IA (não é JSON).", retryable=True)


# ----------------------------- implementações -----------------------------

def _call_openai(pid, pcfg, system, user, images, max_tokens, temperature, timeout=None):
    key = pcfg.get("api_key", "")
    base = pcfg["base_url"].rstrip("/")
    content = [{"type": "text", "text": user}]
    for im in images:
        content.append({"type": "image_url", "image_url": {"url": f"data:{_mime(im)};base64,{_b64(im)}"}})
    msgs = [{"role": "system", "content": system},
            {"role": "user", "content": content if images else user}]
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    if pid == "openrouter":
        headers["X-Title"] = "Automatic Study System"
    payload = {"model": pcfg["model"], "messages": msgs, "temperature": temperature, "max_tokens": max_tokens}
    if pid == "groq" and "gpt-oss" in pcfg["model"]:
        payload["reasoning_effort"] = "low"        # modelo de raciocínio: pensa menos e sobra espaço para a resposta
    try:
        j = _post(base + "/chat/completions", headers, payload, key, timeout)
    except LLMError as e:
        if "reasoning" in str(e).lower() and "reasoning_effort" in payload:
            payload.pop("reasoning_effort")
            j = _post(base + "/chat/completions", headers, payload, key, timeout)
        else:
            raise
    try:
        text = j["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError):
        err = j.get("error") if isinstance(j, dict) else None
        raise LLMError("server", "Resposta inesperada da IA: " + _scrub(err or j, key), retryable=True)
    u = j.get("usage") or {}
    return text, u.get("prompt_tokens", 0), u.get("completion_tokens", 0)


def _call_anthropic(pid, pcfg, system, user, images, max_tokens, temperature, timeout=None):
    key = pcfg.get("api_key", "")
    content = []
    for im in images:
        content.append({"type": "image", "source": {"type": "base64", "media_type": _mime(im), "data": _b64(im)}})
    content.append({"type": "text", "text": user})
    payload = {"model": pcfg["model"], "max_tokens": max_tokens, "temperature": temperature,
               "system": system, "messages": [{"role": "user", "content": content}]}
    headers = {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"}
    j = _post(pcfg["base_url"].rstrip("/") + "/messages", headers, payload, key, timeout)
    try:
        text = "".join(b.get("text", "") for b in j["content"] if b.get("type") == "text")
    except (KeyError, TypeError):
        raise LLMError("server", "Resposta inesperada da IA.", retryable=True)
    u = j.get("usage") or {}
    return text, u.get("input_tokens", 0), u.get("output_tokens", 0)


def _call_gemini(pid, pcfg, system, user, images, max_tokens, temperature, timeout=None):
    key = pcfg.get("api_key", "")
    parts = [{"text": user}]
    for im in images:
        parts.append({"inline_data": {"mime_type": _mime(im), "data": _b64(im)}})
    payload = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
    }
    url = f"{pcfg['base_url'].rstrip('/')}/models/{pcfg['model']}:generateContent"
    headers = {"x-goog-api-key": key, "Content-Type": "application/json"}
    j = _post(url, headers, payload, key, timeout)
    try:
        cand = j["candidates"][0]
        text = "".join(p.get("text", "") for p in cand.get("content", {}).get("parts", []))
    except (KeyError, IndexError, TypeError):
        fb = j.get("promptFeedback") if isinstance(j, dict) else None
        raise LLMError("bad_request", "A IA não devolveu texto (possível bloqueio de conteúdo): " + _scrub(fb or "", key))
    u = j.get("usageMetadata") or {}
    return text, u.get("promptTokenCount", 0), u.get("candidatesTokenCount", 0)


_IMPL = {"openai": _call_openai, "anthropic": _call_anthropic, "gemini": _call_gemini}


def call_provider(pid, pcfg, system, user, images=None, max_tokens=2048, temperature=0.2):
    """Chama UM provedor, com 2 novas tentativas em erros temporários."""
    images = images or []
    if images and not supports_vision(pid, pcfg):
        raise LLMError("vision", f"O modelo '{pcfg.get('model')}' não lê imagens.")
    impl = _IMPL[config.CATALOG[pid]["type"]]
    last = None
    for attempt in range(3):
        try:
            return impl(pid, pcfg, system, user, images, max_tokens, temperature)
        except LLMError as e:
            last = e
            if not e.retryable or attempt == 2:
                raise
            wait = getattr(e, "retry_after", None) or (4, 12)[min(attempt, 1)]
            if e.kind == "rate" and wait > 20:   # cota esgotada: melhor trocar de IA
                raise
            _sleep(min(wait, 20))
    raise last


def list_models(pid, pcfg):
    """Pergunta ao próprio provedor quais modelos existem (lista real, ao vivo)."""
    key = pcfg.get("api_key", "")
    base = pcfg["base_url"].rstrip("/")
    typ = config.CATALOG[pid]["type"]
    try:
        if typ == "anthropic":
            r = requests.get(base + "/models", headers={"x-api-key": key, "anthropic-version": "2023-06-01"}, timeout=30)
        elif typ == "gemini":
            r = requests.get(base + "/models", headers={"x-goog-api-key": key}, timeout=30, params={"pageSize": 200})
        else:
            h = {"Authorization": f"Bearer {key}"} if key else {}
            r = requests.get(base + "/models", headers=h, timeout=30)
    except requests.exceptions.RequestException as e:
        raise LLMError("network", "Falha de conexão: " + _scrub(e, key))
    if r.status_code >= 400:
        _raise_http(r, key)
    j = r.json()
    if typ == "gemini":
        return sorted(m["name"].split("/", 1)[-1] for m in j.get("models", [])
                      if "generateContent" in m.get("supportedGenerationMethods", []))
    return sorted(m.get("id") for m in j.get("data", []) if m.get("id"))


_BAD = re.compile(r"image|imagen|tts|audio|embed|live|guard|whisper|orpheus|moderat|realtime|transcribe|dall|sora|veo|robotics|aqa|search|rerank|allam|computer-use|native-audio|thinking-exp|learnlm|gemma-3n", re.I)


def _version(name):
    m = re.findall(r"\d+(?:\.\d+)?", name)
    return float(m[0]) if m else 0.0


def pick_model(pid, ids, current="", prefer_light=False):
    """Escolhe, entre os modelos que o provedor lista, um adequado para responder questões."""
    ok = [i for i in ids if i != current and not _BAD.search(i)]
    if pid == "openrouter":
        ok = [i for i in ok if i.endswith(":free")]
    if not ok:
        return None
    prefs = {"gemini": ("flash",), "groq": ("gpt-oss-120b", "gpt-oss-20b", "llama"), "claude": ("haiku", "sonnet"),
             "openai": ("mini",), "deepseek": ("chat",), "openrouter": ("llama", "gemini", "deepseek", "qwen"), "local": ("",)}.get(pid, ("",))
    if prefer_light:
        light = [i for i in ok if re.search(r"lite|mini|small|8b|20b|haiku|flash", i)]
        if light:
            return sorted(light, key=lambda x: (0 if re.search(r"lite|mini|small|8b|20b|haiku", x) else 1, -_version(x), len(x)))[0]
    for key in prefs:
        cand = [i for i in ok if key in i and (pid != "gemini" or "lite" not in i)] or [i for i in ok if key in i]
        if cand:
            return sorted(cand, key=lambda x: (-_version(x), len(x)))[0]
    return sorted(ok, key=lambda x: (-_version(x), len(x)))[0]


def auto_fix_model(pid, pcfg):
    """O modelo não existe mais: pergunta ao provedor a lista atual e troca para um adequado."""
    ids = list_models(pid, pcfg)
    new = pick_model(pid, ids, pcfg.get("model", ""))
    if not new:
        raise LLMError("model", "O provedor não listou nenhum modelo de texto utilizável para a sua chave.")
    config.update({"providers": {pid: {"model": new}}})
    return new


def test_provider(pid, pcfg):
    """Teste rápido (até ~25 s, sem reenvios). Se o modelo não existir, troca sozinho e tenta de novo."""
    impl = _IMPL[config.CATALOG[pid]["type"]]
    note = ""
    for attempt in range(2):
        try:
            text, tin, tout = impl(pid, pcfg, "Responda apenas: OK", "Teste de conexão.", [], 64, 0, 25)
            config.add_usage(pid, tin, tout)
            return (text.strip()[:60] or "(resposta vazia, mas a conexão funciona)") + note
        except LLMError as e:
            if e.kind == "model" and attempt == 0:
                new = auto_fix_model(pid, pcfg)
                note = f" — o modelo anterior não existe mais; troquei automaticamente para '{new}'"
                pcfg = dict(pcfg, model=new)
                continue
            if e.kind == "network":
                raise LLMError("network", str(e) + " Verifique a internet, o antivírus/firewall e se o endereço do provedor abre no navegador.")
            raise


# ----------------------------- roteador -----------------------------

class Router:
    """Tenta a IA principal; em caso de erro/indisponibilidade usa as reservas.

    `allowed` = lista de provedores que o usuário autorizou a receber ESTE documento.
    `budget` = dict mutável {"used": n} para o limite de chamadas por documento.
    """
    _cooldown = {}  # pid -> timestamp até quando evitar

    def __init__(self, allowed=None, budget=None):
        self.allowed = allowed
        self.budget = budget if budget is not None else {"used": 0}
        self.last_provider = None
        self.last_model = None

    def complete(self, system, user, images=None, max_tokens=None, temperature=0.2, prefer_other_than=None):
        cfg = config.load()
        lim = cfg["limits"]
        chain = config.provider_chain(cfg)
        if self.allowed is not None:
            chain = [p for p in chain if p in self.allowed]
        if prefer_other_than and prefer_other_than in chain and len(chain) > 1:
            chain = [p for p in chain if p != prefer_other_than] + [prefer_other_than]
        failures = []
        if not chain:
            raise AllProvidersFailed([("-", "config", "Nenhuma IA habilitada e autorizada. Abra 'Configurações de IA'.")])
        today = config.usage_today()
        for pid in chain:
            pcfg = cfg["providers"][pid]
            label = config.CATALOG[pid]["label"]
            if config.is_paid(pid, pcfg) and not cfg["allow_paid"]:
                failures.append((label, "paid", "Serviço pago bloqueado (autorize em Configurações de IA)."))
                continue
            if today["requests"] + 0 >= lim["requests_per_day"]:
                raise AllProvidersFailed(failures + [(label, "limit", f"Limite diário de {lim['requests_per_day']} chamadas atingido.")])
            if self.budget["used"] >= lim["requests_per_doc"]:
                raise AllProvidersFailed(failures + [(label, "limit", f"Limite de {lim['requests_per_doc']} chamadas por documento atingido.")])
            if self._cooldown.get((storage.current_uid(), pid), 0) > time.time():
                failures.append((label, "cooldown", "Em pausa temporária após erro recente."))
                continue
            if images and not supports_vision(pid, pcfg):
                failures.append((label, "vision", f"Modelo '{pcfg['model']}' não lê imagens."))
                continue
            try:
                self.budget["used"] += 1
                text, tin, tout = call_provider(pid, pcfg, system, user, images,
                                                max_tokens or lim["max_output_tokens"], temperature)
                config.add_usage(pid, tin, tout)
                self.last_provider, self.last_model = pid, pcfg["model"]
                return text
            except LLMError as e:
                if e.kind == "model":
                    try:
                        new = auto_fix_model(pid, pcfg)
                        text, tin, tout = call_provider(pid, dict(pcfg, model=new), system, user, images,
                                                        max_tokens or lim["max_output_tokens"], temperature)
                        config.add_usage(pid, tin, tout)
                        self.last_provider, self.last_model = pid, new
                        return text
                    except LLMError as e2:
                        e = e2
                if e.kind in ("server", "rate"):
                    try:                                  # modelo sobrecarregado: tenta outro modelo do mesmo provedor
                        alt = pick_model(pid, list_models(pid, pcfg), pcfg["model"], prefer_light=True)
                        if alt:
                            text, tin, tout = call_provider(pid, dict(pcfg, model=alt), system, user, images,
                                                            max_tokens or lim["max_output_tokens"], temperature)
                            config.add_usage(pid, tin, tout)
                            self.last_provider, self.last_model = pid, alt
                            return text
                    except LLMError:
                        pass
                failures.append((label, e.kind, str(e)))
                if e.kind in ("auth", "quota"):
                    self._cooldown[(storage.current_uid(), pid)] = time.time() + 600
                elif e.kind in ("rate", "server", "network"):
                    self._cooldown[(storage.current_uid(), pid)] = time.time() + 45
        raise AllProvidersFailed(failures)
