import os

DEFAULT_LLM_PROVIDER = "deepseek"
SUPPORTED_LLM_PROVIDERS = ("deepseek", "openai")
SUPPORTED_CHAT_MODELS = (
    "gpt-5.5",
    "gpt-5.4",
    "deepseek-v4-flash",
    "deepseek-v4-pro",
)

_PROVIDER_LABELS = {
    "deepseek": "DeepSeek",
    "openai": "ChatGPT",
}

_MODEL_PROVIDER_MAP = {
    "gpt-5.5": "openai",
    "gpt-5.4": "openai",
    "deepseek-v4-flash": "deepseek",
    "deepseek-v4-pro": "deepseek",
}

_DEFAULT_MODEL_BY_PROVIDER = {
    "openai": "gpt-5.5",
    "deepseek": "deepseek-v4-flash",
}

_DEFAULT_API_MODEL_BY_PROVIDER = {
    "openai": "gpt-4.1-mini",
    "deepseek": "deepseek-chat",
}


def normalize_llm_provider(provider: str | None) -> str:
    normalized = (provider or DEFAULT_LLM_PROVIDER).strip().lower()
    if normalized not in SUPPORTED_LLM_PROVIDERS:
        supported = ", ".join(SUPPORTED_LLM_PROVIDERS)
        raise ValueError(
            f"Unsupported llm provider: {normalized}. "
            f"Supported providers for Reneta are: {supported}."
        )
    return normalized


def normalize_model_name(model_name: str | None) -> str:
    normalized = (model_name or "").strip()
    if not normalized:
        raise ValueError("Model name is required.")
    if normalized not in SUPPORTED_CHAT_MODELS:
        supported = ", ".join(SUPPORTED_CHAT_MODELS)
        raise ValueError(
            f"Unsupported model name: {normalized}. "
            f"Supported models for Reneta are: {supported}."
        )
    return normalized


def infer_llm_provider_from_model(model_name: str) -> str:
    normalized_model = normalize_model_name(model_name)
    return _MODEL_PROVIDER_MAP[normalized_model]


def default_model_for_provider(provider: str | None) -> str:
    normalized_provider = normalize_llm_provider(provider)
    return _DEFAULT_MODEL_BY_PROVIDER[normalized_provider]


def api_model_for_chat_model(model_name: str) -> str:
    normalized_model = normalize_model_name(model_name)
    provider = infer_llm_provider_from_model(normalized_model)
    if normalized_model == "gpt-5.5":
        return (
            os.getenv("OPENAI_GPT_55_MODEL_NAME", "").strip()
            or os.getenv("OPENAI_MODEL_NAME", "").strip()
            or _DEFAULT_API_MODEL_BY_PROVIDER[provider]
        )
    if normalized_model == "gpt-5.4":
        return (
            os.getenv("OPENAI_GPT_54_MODEL_NAME", "").strip()
            or os.getenv("OPENAI_MODEL_NAME", "").strip()
            or _DEFAULT_API_MODEL_BY_PROVIDER[provider]
        )
    if normalized_model == "deepseek-v4-flash":
        return (
            os.getenv("DEEPSEEK_FLASH_MODEL_NAME", "").strip()
            or os.getenv("DEEPSEEK_MODEL_NAME", "").strip()
            or _DEFAULT_API_MODEL_BY_PROVIDER[provider]
        )
    if normalized_model == "deepseek-v4-pro":
        return (
            os.getenv("DEEPSEEK_PRO_MODEL_NAME", "").strip()
            or os.getenv("DEEPSEEK_MODEL_NAME", "").strip()
            or _DEFAULT_API_MODEL_BY_PROVIDER[provider]
        )
    return normalized_model


def llm_provider_label(provider: str | None) -> str:
    return _PROVIDER_LABELS[normalize_llm_provider(provider)]
