"""Configurações, chaves de API e controle de consumo.

As chaves ficam SOMENTE neste computador (dados/config.json, permissão 600) e
nunca são devolvidas ao navegador: a interface recebe apenas os 4 últimos caracteres.
"""
import copy
import os
import threading
import time

from . import security, storage

# cost: "free" (sem custo), "free_tier" (camada gratuita com limites), "paid" (pago)
CATALOG = {
    "groq": {
        "label": "Groq", "type": "openai", "base_url": "https://api.groq.com/openai/v1",
        "cost": "free_tier", "key_url": "https://console.groq.com/keys",
        "models": ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "meta-llama/llama-4-scout-17b-16e-instruct"],
        "note": "Camada gratuita generosa e muito rápida (com limites por minuto/dia). Os modelos gpt-oss só leem texto (para imagens use o Gemini).",
        "env": "GROQ_API_KEY",
    },
    "gemini": {
        "label": "Gemini (Google)", "type": "gemini", "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "cost": "free_tier", "key_url": "https://aistudio.google.com/apikey",
        "models": ["gemini-3.8-flash", "gemini-2.5-flash", "gemini-2.5-flash-lite"],
        "note": "Camada gratuita no Google AI Studio (com limites). Lê imagens e PDFs digitalizados. Atenção: se o projeto da chave tiver cobrança ativada, pode haver custo.",
        "env": "GEMINI_API_KEY",
    },
    "openrouter": {
        "label": "OpenRouter", "type": "openai", "base_url": "https://openrouter.ai/api/v1",
        "cost": "free_tier", "key_url": "https://openrouter.ai/keys",
        "models": ["meta-llama/llama-3.3-70b-instruct:free", "google/gemini-2.0-flash-exp:free", "deepseek/deepseek-chat-v3-0324:free"],
        "note": "Modelos terminados em ':free' não têm custo. Qualquer outro modelo é PAGO e fica bloqueado até você permitir.",
        "env": "OPENROUTER_API_KEY",
    },
    "deepseek": {
        "label": "DeepSeek", "type": "openai", "base_url": "https://api.deepseek.com",
        "cost": "paid", "key_url": "https://platform.deepseek.com/api_keys",
        "models": ["deepseek-chat", "deepseek-reasoner"],
        "note": "Serviço pago (barato, cobrado por uso). Não lê imagens.",
        "env": "DEEPSEEK_API_KEY",
    },
    "claude": {
        "label": "Claude (Anthropic)", "type": "anthropic", "base_url": "https://api.anthropic.com/v1",
        "cost": "paid", "key_url": "https://console.anthropic.com/settings/keys",
        "models": ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"],
        "note": "Serviço pago (cobrado por uso). Lê imagens e PDFs digitalizados.",
        "env": "ANTHROPIC_API_KEY",
    },
    "openai": {
        "label": "ChatGPT (OpenAI)", "type": "openai", "base_url": "https://api.openai.com/v1",
        "cost": "paid", "key_url": "https://platform.openai.com/api-keys",
        "models": ["gpt-4o-mini", "gpt-4o"],
        "note": "Serviço pago (cobrado por uso). Lê imagens.",
        "env": "OPENAI_API_KEY",
    },
    "local": {
        "label": "Modelo local (Ollama / LM Studio)", "type": "openai", "base_url": "http://localhost:11434/v1",
        "cost": "free", "key_url": "https://ollama.com/download",
        "models": ["llama3.1", "qwen2.5", "llama3.2-vision"],
        "note": "Roda no seu computador: gratuito e nada sai da sua máquina. Qualquer servidor compatível com a API da OpenAI funciona (Ollama, LM Studio, llama.cpp).",
        "env": "",
        "no_key": True,
    },
}

DEFAULT_LIMITS = {
    "requests_per_day": 400,     # total de chamadas às IAs por dia
    "requests_per_doc": 250,     # por documento processado
    "max_output_tokens": 4096,   # por resposta
}

DEFAULT_SETTINGS = {
    "providers": {
        pid: {"enabled": pid in ("groq", "gemini"), "api_key": "", "model": c["models"][0],
              "base_url": c["base_url"], "vision": "auto"}
        for pid, c in CATALOG.items()
    },
    "primary": "groq",
    "fallback_order": ["gemini", "openrouter", "local", "deepseek", "claude", "openai"],
    "allow_paid": False,
    "auto_consent": False,     # autoriza de antemão o envio às IAs habilitadas (opt-in explícito do usuário)
    "limits": DEFAULT_LIMITS,
    "retention_days": 7,
}

_lock = threading.RLock()


def _path():
    return storage.data_dir() / "config.json"


def _merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def _caps():
    """Tetos definidos pelo operador do site (SaaS)."""
    return {"requests_per_day": int(os.environ.get("MAX_REQUESTS_PER_DAY", 200)),
            "requests_per_doc": int(os.environ.get("MAX_REQUESTS_PER_DOC", 120)),
            "max_output_tokens": int(os.environ.get("MAX_OUTPUT_TOKENS", 3000))}


def _harden(cfg):
    """No SaaS: sem servidor local, sem URL personalizada (evita SSRF), limites com teto."""
    if not storage.saas():
        return cfg
    for pid, c in CATALOG.items():
        cfg["providers"][pid]["base_url"] = c["base_url"]
    cfg["providers"]["local"]["enabled"] = False
    cfg["fallback_order"] = [p for p in cfg["fallback_order"] if p != "local"]
    if cfg["primary"] == "local":
        cfg["primary"] = "groq"
    for k, cap in _caps().items():
        cfg["limits"][k] = min(int(cfg["limits"][k]), cap)
    return cfg


def load_raw() -> dict:
    """Config como está no disco (chaves decifradas), sem chaves do ambiente."""
    with _lock:
        cfg = _merge(DEFAULT_SETTINGS, storage.read_json(_path(), {}) or {})
    for p in cfg["providers"].values():
        p["api_key"] = security.decrypt(p.get("api_key", "")) if storage.saas() else p.get("api_key", "")
    return cfg


def load() -> dict:
    cfg = load_raw()
    # chaves compartilhadas do operador (variáveis de ambiente) — no SaaS só para provedores gratuitos
    for pid, c in CATALOG.items():
        env = c.get("env")
        if env and not cfg["providers"][pid].get("api_key") and os.environ.get(env):
            if storage.saas() and (c["cost"] == "paid" or pid == "local"):
                continue
            cfg["providers"][pid]["api_key"] = os.environ[env]
    return _harden(cfg)


def save(cfg: dict) -> None:
    cfg = copy.deepcopy(cfg)
    if storage.saas():
        for p_ in cfg["providers"].values():
            p_["api_key"] = security.encrypt(p_.get("api_key", ""))
    with _lock:
        p = _path()
        storage.write_json(p, cfg)
        storage.secure_file(p)


def _hint(key: str) -> str:
    return ("••••" + key[-4:]) if key and len(key) > 6 else ("••••" if key else "")


def public_view(cfg: dict) -> dict:
    """Versão segura para o navegador: SEM chaves."""
    out = copy.deepcopy(cfg)
    for pid, p in out["providers"].items():
        key = p.pop("api_key", "")
        p["has_key"] = bool(key)
        p["key_hint"] = _hint(key)
    out["catalog"] = {
        pid: {k: v for k, v in c.items() if k not in ("env",)} for pid, c in CATALOG.items()
    }
    out["mode"] = "saas" if storage.saas() else "local"
    if storage.saas():
        out["providers"].pop("local", None)
        out["catalog"].pop("local", None)
        out["fallback_order"] = [p for p in out["fallback_order"] if p != "local"]
        out["caps"] = _caps()
        # provedor com chave compartilhada do site (sem custo para o usuário)
        for pid, c in CATALOG.items():
            if pid in out["providers"] and c.get("env") and os.environ.get(c["env"]) and c["cost"] != "paid":
                out["providers"][pid]["shared_key"] = True
    return out


def update(patch: dict) -> dict:
    """Aplica alterações vindas da interface. Chave vazia/ausente = mantém a atual."""
    with _lock:
        cfg = load_raw()
        for pid, pp in (patch.get("providers") or {}).items():
            if pid not in CATALOG:
                continue
            cur = cfg["providers"][pid]
            if pp.get("clear_key"):
                cur["api_key"] = ""
            elif isinstance(pp.get("api_key"), str) and pp["api_key"].strip():
                cur["api_key"] = pp["api_key"].strip()
            for f in ("enabled",):
                if f in pp:
                    cur[f] = bool(pp[f])
            for f in (("model",) if storage.saas() else ("model", "base_url")):
                if isinstance(pp.get(f), str) and pp[f].strip():
                    cur[f] = pp[f].strip()
            if pp.get("vision") in ("auto", "yes", "no"):
                cur["vision"] = pp["vision"]
        if patch.get("primary") in CATALOG:
            cfg["primary"] = patch["primary"]
        if isinstance(patch.get("fallback_order"), list):
            cfg["fallback_order"] = [p for p in patch["fallback_order"] if p in CATALOG]
        if "allow_paid" in patch:
            cfg["allow_paid"] = bool(patch["allow_paid"])
        if "auto_consent" in patch:
            cfg["auto_consent"] = bool(patch["auto_consent"])
        lim = patch.get("limits") or {}
        for k, dflt in DEFAULT_LIMITS.items():
            if k in lim:
                try:
                    cfg["limits"][k] = max(1, int(lim[k]))
                except (TypeError, ValueError):
                    cfg["limits"][k] = dflt
        if "retention_days" in patch:
            try:
                cfg["retention_days"] = max(0, int(patch["retention_days"]))
            except (TypeError, ValueError):
                pass
        save(cfg)
        return load()


def provider_chain(cfg: dict) -> list:
    """Ordem de tentativa: principal e depois os reservas, só os habilitados."""
    order = [cfg["primary"]] + [p for p in cfg["fallback_order"] if p != cfg["primary"]]
    seen, out = set(), []
    for pid in order:
        if pid in seen or pid not in CATALOG:
            continue
        seen.add(pid)
        p = cfg["providers"][pid]
        if storage.saas() and pid == "local":
            continue
        if p.get("enabled") and (p.get("api_key") or CATALOG[pid].get("no_key")):
            out.append(pid)
    return out


def is_paid(pid: str, pcfg: dict) -> bool:
    """O uso deste provedor/modelo pode gerar cobrança?"""
    cost = CATALOG[pid]["cost"]
    if pid == "openrouter":
        return not pcfg.get("model", "").endswith(":free")
    return cost == "paid"


# ---------------- Controle de consumo ----------------
_usage_lock = threading.RLock()


def _usage_path():
    return storage.data_dir() / "usage.json"


def usage_today() -> dict:
    day = time.strftime("%Y-%m-%d")
    with _usage_lock:
        u = storage.read_json(_usage_path(), {}) or {}
    return u.get(day, {"requests": 0, "tokens_in": 0, "tokens_out": 0, "by_provider": {}})


def add_usage(pid: str, tin: int = 0, tout: int = 0) -> None:
    day = time.strftime("%Y-%m-%d")
    with _usage_lock:
        u = storage.read_json(_usage_path(), {}) or {}
        u = {day: u.get(day, {"requests": 0, "tokens_in": 0, "tokens_out": 0, "by_provider": {}})}
        d = u[day]
        d["requests"] += 1
        d["tokens_in"] += int(tin or 0)
        d["tokens_out"] += int(tout or 0)
        bp = d["by_provider"].setdefault(pid, {"requests": 0})
        bp["requests"] += 1
        storage.write_json(_usage_path(), u)
