"""
Reneta Configuration Management

Simple configuration class for centralizing common settings.
Maintains full backward compatibility with existing code.
"""

import os
from dataclasses import dataclass


@dataclass
class RenetaConfig:
    """Central configuration for Reneta agent.

    All settings are optional and have sensible defaults.
    API keys are still read from environment variables to maintain
    compatibility with existing .env file structure.

    Usage:
        # Create config with defaults
        config = RenetaConfig()

        # Override specific settings
        config = RenetaConfig(llm="gpt-4", timeout_seconds=1200)

        # Modify after creation
        config.path = "./custom_data"
    """

    # Data and execution settings
    path: str = "./data"
    timeout_seconds: int = 600

    # LLM settings (API keys still from environment)
    llm: str = "claude-sonnet-4-6"
    temperature: float = 0.7

    # Tool settings
    use_tool_retriever: bool = True
    rewrite_user_query: bool = True
    dynamic_mcp_registration: bool = True
    mcp_server_top_k: int = 8
    mcp_tool_top_k: int = 12
    mcp_server_candidate_pool: int = 24

    # Data licensing settings
    commercial_mode: bool = False  # If True, excludes non-commercial datasets

    # Custom model settings (for custom LLM serving)
    base_url: str | None = None
    api_key: str | None = None  # Only for custom models, not provider API keys

    # LLM source (auto-detected if None)
    source: str | None = None

    # Third-party integrations
    protocols_io_access_token: str | None = None

    def __post_init__(self):
        """Load any environment variable overrides if they exist."""
        # Check for environment variable overrides (optional)
        if os.getenv("STRATA_BIO_PATH") or os.getenv("STRATA_BIO_DATA_PATH"):
            self.path = os.getenv("STRATA_BIO_PATH") or os.getenv("STRATA_BIO_DATA_PATH")
        if os.getenv("STRATA_BIO_TIMEOUT_SECONDS"):
            self.timeout_seconds = int(os.getenv("STRATA_BIO_TIMEOUT_SECONDS"))
        if os.getenv("STRATA_BIO_LLM") or os.getenv("STRATA_BIO_LLM_MODEL"):
            self.llm = os.getenv("STRATA_BIO_LLM") or os.getenv("STRATA_BIO_LLM_MODEL")
        if os.getenv("STRATA_BIO_USE_TOOL_RETRIEVER"):
            self.use_tool_retriever = os.getenv("STRATA_BIO_USE_TOOL_RETRIEVER").lower() == "true"
        if os.getenv("STRATA_BIO_REWRITE_USER_QUERY"):
            self.rewrite_user_query = os.getenv("STRATA_BIO_REWRITE_USER_QUERY").lower() == "true"
        if os.getenv("STRATA_BIO_DYNAMIC_MCP_REGISTRATION"):
            self.dynamic_mcp_registration = os.getenv("STRATA_BIO_DYNAMIC_MCP_REGISTRATION").lower() == "true"
        if os.getenv("STRATA_BIO_MCP_SERVER_TOP_K"):
            self.mcp_server_top_k = int(os.getenv("STRATA_BIO_MCP_SERVER_TOP_K"))
        if os.getenv("STRATA_BIO_MCP_TOOL_TOP_K"):
            self.mcp_tool_top_k = int(os.getenv("STRATA_BIO_MCP_TOOL_TOP_K"))
        if os.getenv("STRATA_BIO_MCP_SERVER_CANDIDATE_POOL"):
            self.mcp_server_candidate_pool = int(os.getenv("STRATA_BIO_MCP_SERVER_CANDIDATE_POOL"))
        if os.getenv("STRATA_BIO_COMMERCIAL_MODE"):
            self.commercial_mode = os.getenv("STRATA_BIO_COMMERCIAL_MODE").lower() == "true"
        if os.getenv("STRATA_BIO_TEMPERATURE"):
            self.temperature = float(os.getenv("STRATA_BIO_TEMPERATURE"))
        if os.getenv("STRATA_BIO_CUSTOM_BASE_URL"):
            self.base_url = os.getenv("STRATA_BIO_CUSTOM_BASE_URL")
        if os.getenv("STRATA_BIO_CUSTOM_API_KEY"):
            self.api_key = os.getenv("STRATA_BIO_CUSTOM_API_KEY")
        if os.getenv("STRATA_BIO_SOURCE"):
            self.source = os.getenv("STRATA_BIO_SOURCE")

        # Protocols.io access token (prefer specific env vars)
        env_token = os.getenv("PROTOCOLS_IO_ACCESS_TOKEN") or os.getenv("RENETA_PROTOCOLS_IO_ACCESS_TOKEN")
        if env_token:
            self.protocols_io_access_token = env_token

    def to_dict(self) -> dict:
        """Convert config to dictionary for easy access."""
        return {
            "path": self.path,
            "timeout_seconds": self.timeout_seconds,
            "llm": self.llm,
            "temperature": self.temperature,
            "use_tool_retriever": self.use_tool_retriever,
            "rewrite_user_query": self.rewrite_user_query,
            "dynamic_mcp_registration": self.dynamic_mcp_registration,
            "mcp_server_top_k": self.mcp_server_top_k,
            "mcp_tool_top_k": self.mcp_tool_top_k,
            "mcp_server_candidate_pool": self.mcp_server_candidate_pool,
            "commercial_mode": self.commercial_mode,
            "base_url": self.base_url,
            "api_key": self.api_key,
            "source": self.source,
        }


# Global default config instance (optional, for convenience)
default_config = RenetaConfig()
