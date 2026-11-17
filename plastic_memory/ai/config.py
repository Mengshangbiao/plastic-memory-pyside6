"""AI provider presets, role configuration, and legacy settings compatibility."""

AI_PROVIDERS = {
    "zhihu": {
        "label": "知乎直答",
        "base": "https://developer.zhihu.com/v1",
        "model": "zhida-thinking-1p5",
        "models": ["zhida-thinking-1p5", "zhida-fast-1p5"],
        "timestamp_header": True,         # 需补 X-Request-Timestamp
        "extra_body": False,              # body 仅三字段
        "key_field": "ai_api_key_zhihu",
        "key_hint": "知乎开放平台的 access_secret",
        "console": "https://developer.zhihu.com/profile",
    },
    "deepseek": {
        "label": "DeepSeek",
        "base": "https://api.deepseek.com",
        "model": "deepseek-chat",
        "models": ["deepseek-chat", "deepseek-reasoner"],
        "timestamp_header": False,
        "extra_body": True,               # 保留 temperature / max_tokens
        "key_field": "ai_api_key_deepseek",
        "key_hint": "DeepSeek 平台创建的 sk-… 密钥",
        "console": "https://platform.deepseek.com/api_keys",
    },
    "custom": {
        "label": "自定义（OpenAI 兼容）",
        "base": "https://api.deepseek.com",
        "model": "deepseek-chat",
        "models": [],
        "timestamp_header": False,
        "extra_body": True,               # 行为同 DeepSeek
        "key_field": "ai_api_key_custom",
        "key_hint": "该服务商提供的 API Key",
        "console": "",
    },
}

AI_PROVIDER_DEFAULT = "zhihu"

AI_DEFAULTS = {"ai_base_url": AI_PROVIDERS["deepseek"]["base"],
               "ai_model": AI_PROVIDERS["deepseek"]["model"],
               "ai_provider": AI_PROVIDER_DEFAULT}

IMAGE_PROVIDERS = {
    "qwen": {
        "label": "千问（百炼）",
        "base": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-image-3.0",
        "models": ["qwen-image-3.0", "qwen-image-3.0-pro",
                   "qwen-image-2.1-turbo", "qwen-image-2.1-pro"],
        "key_field": "image_api_key_qwen",
        "key_hint": "百炼控制台的 DASHSCOPE_API_KEY",
        "console": "https://bailian.console.aliyun.com/",
        "api_mode": "openai_image",       # 同步 /images/generations
        "submit_path": "/images/generations",
        "task_path": "/tasks/{task_id}",
    },
    "custom_image": {
        "label": "自定义图像接口",
        "base": "",
        "model": "",
        "models": [],
        "key_field": "image_api_key_custom",
        "key_hint": "图像服务商提供的 API Key",
        "console": "",
        "api_mode": "openai_image",
        "submit_path": "/images/generations",
        "task_path": "/tasks/{task_id}",
    },
}

AI_ROLES = {
    "writer": {
        "label": "编剧 AI", "tab": "编剧", "kind": "text",
        "desc": "把灵感梳理成故事线，再把故事线转成剧情节点。",
    },
    "director": {
        "label": "导演 AI", "tab": "导演", "kind": "text",
        "desc": "分场、分镜、选角、选素材，输出可编译的导演方案。",
    },
    "painter": {
        "label": "画师 AI", "tab": "画师", "kind": "image",
        "desc": "按素材规格生成背景、立绘、半身与道具，生成后自动入库。",
    },
}

AI_ROLE_ORDER = ("writer", "director", "painter")

AI_ROLE_DEFAULT_PROVIDER = {"writer": "zhihu", "director": "deepseek", "painter": "qwen"}


def ai_role_provider_table(role):
    return IMAGE_PROVIDERS if AI_ROLES[role]["kind"] == "image" else AI_PROVIDERS


def ai_role_provider_conf(role, name):
    table = ai_role_provider_table(role)
    return table.get(name) or table[AI_ROLE_DEFAULT_PROVIDER[role]]


def ai_role_cfg(settings, role="writer"):
    """取某个 AI 角色的通道配置：{provider, base, model, key, keys}。

    · 新配置存在 settings["ai_roles"][role]；
    · 老配置（只有 ai_provider / ai_api_key_*）自动当成「编剧」角色迁移；
    · 缺字段一律用该角色默认通道预设兜底，不因为老 settings 崩。
    """
    role = role if role in AI_ROLES else "writer"
    default_prov = AI_ROLE_DEFAULT_PROVIDER[role]
    table = ai_role_provider_table(role)
    roles = settings.get("ai_roles")
    raw = roles.get(role) if isinstance(roles, dict) else None
    cfg = dict(raw) if isinstance(raw, dict) else {}
    if role == "writer" and not cfg:
        provider = ai_resolve_provider(settings)
        conf = ai_provider_conf(provider)
        cfg = {"provider": provider,
               "base": settings.get("ai_base_url") or conf["base"],
               "model": settings.get("ai_model") or conf["model"],
               "key": ai_get_key(settings, provider)}
    provider = str(cfg.get("provider") or default_prov)
    if provider not in table:
        provider = default_prov
    conf = table[provider]
    base = str(cfg.get("base") or conf["base"]).strip().rstrip("/")
    if base and not base.startswith(("http://", "https://")):
        base = "https://" + base
    model = str(cfg.get("model") or conf["model"]).strip()
    keys = cfg.get("keys") if isinstance(cfg.get("keys"), dict) else {}
    keys = {str(k): str(v).strip() for k, v in keys.items() if str(v).strip()}
    key = str(cfg.get("key") or keys.get(provider) or "").strip()
    if role == "writer" and not key:
        key = ai_get_key(settings, provider)      # 老配置的分通道字段
    return {"provider": provider, "base": base, "model": model,
            "key": key, "keys": keys}


def ai_provider_conf(name):
    """取通道预设；名字不认识时回落到默认通道（不崩）。"""
    return AI_PROVIDERS.get(name) or AI_PROVIDERS[AI_PROVIDER_DEFAULT]


def ai_resolve_provider(settings):
    """判定当前通道，兼容没有 ai_provider 字段的老 settings.json。

    老配置只有 ai_base_url 时，按地址反推通道：认得出 DeepSeek 就走
    DeepSeek，认得出知乎就走知乎，都不认识则按「自定义」处理，
    绝不因为读不到新字段而崩溃或清空用户已填的 Key。
    """
    name = str(settings.get("ai_provider") or "").strip()
    if name in AI_PROVIDERS:
        return name
    base = str(settings.get("ai_base_url") or "").strip().lower()
    if not base:
        return AI_PROVIDER_DEFAULT
    if "developer.zhihu.com" in base:
        return "zhihu"
    if "deepseek.com" in base:
        return "deepseek"
    return "custom"


def ai_get_key(settings, provider=None):
    """取当前通道的 Key：优先分通道字段，回落到老的公共字段。"""
    provider = provider or ai_resolve_provider(settings)
    conf = ai_provider_conf(provider)
    key = str(settings.get(conf["key_field"]) or "").strip()
    if key:
        return key
    # 老版本只有一个 ai_api_key：仅当它确实属于本通道时才沿用
    legacy = str(settings.get("ai_api_key") or "").strip()
    if legacy and ai_resolve_provider(settings) == provider:
        return legacy
    return ""


PAINTER_PRESETS = {
    "bg": {"label": "背景", "cat": "bg", "size": "1664x928",
           "transparent": False},
    "char_full": {"label": "人物全身", "cat": "char", "size": "928x1664",
                  "transparent": True},
    "char_bust": {"label": "人物半身", "cat": "char", "size": "928x1664",
                  "transparent": True},
    "item": {"label": "道具", "cat": "item", "size": "1024x1024",
             "transparent": True},
}
