from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore", hide_input_in_errors=True)
    production: bool = False
    trusted_hosts: str = "127.0.0.1,localhost,testserver"
    allow_registration: bool = True
    pdf_parser: Literal["pymupdf", "docling"] = "pymupdf"
    parser_url: str = ""
    parser_artifacts: str = ""
    parser_timeout_seconds: int = Field(240, ge=10, le=900)
    max_documents: int = Field(100, ge=1, le=10000)
    max_versions: int = Field(5, ge=2, le=100)
    max_jobs: int = Field(4, ge=1, le=50)
    s3_bucket: str = ""
    s3_endpoint: str = ""
    storage_prefix: str = Field("polaris", pattern="^[a-zA-Z0-9_-]+$")
    clamd_host: str = ""
    clamd_port: int = Field(3310, ge=1, le=65535)
    max_attempts: int = Field(3, ge=1, le=8)
    lease_seconds: int = Field(120, ge=30, le=1800)
    database_url: SecretStr
    web_origins: str = Field(min_length=1)
    window_turns: int = Field(4, ge=1, le=12)
    pinecone_api_key: SecretStr = SecretStr("")
    pinecone_index_host: str = Field("", pattern=r"^(?:https://)?[a-z0-9.-]+\.pinecone\.io$|^$")
    pinecone_namespace: str = Field(pattern=r"^[a-z0-9-]{3,32}$")
    pinecone_embed_model: str = Field(min_length=1)
    pinecone_dimension: int = Field(ge=1, le=2048)
    memory_min_score: float = Field(ge=0, le=1)
    document_min_score: float = Field(ge=0, le=1)
    groq_api_key: SecretStr = SecretStr("")
    groq_text_model: str = ""
    gemini_api_key: SecretStr = SecretStr("")
    gemini_vision_model: str = ""

    nvidia_api_key: SecretStr = SecretStr("")
    nvidia_text_model: str = Field("", pattern=r"^(?:nvidia_nim/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)?$")
    llm_timeout_seconds: int = Field(default=24, ge=2, le=90)

    @model_validator(mode="after")
    def validate_providers(self):
        if not self.origins or not self.hosts:
            raise ValueError("Configure trusted web origins and hosts.")
        if self.s3_endpoint and not self.s3_endpoint.startswith("https://"):
            raise ValueError("Storage endpoint must use HTTPS.")
        if self.production:
            if self.parser_url != "http://parser:7100" and not self.parser_url.startswith("https://"):
                raise ValueError("Use the isolated parser or an HTTPS parser endpoint.")
            if any(urlsplit(url).scheme != "https" or not urlsplit(url).hostname for url in self.origins):
                raise ValueError("Production requires HTTPS origins.")
            if self.allow_registration or any("*" in host or host == "testserver" for host in self.hosts):
                raise ValueError("Disable public registration and set explicit trusted hosts.")
            if not (self.parser_url and self.s3_bucket and self.clamd_host and self.semantic and self.groq_api_key):
                raise ValueError("Production requires private storage, malware scanning, Pinecone and Groq.")
        for provider, model, key in (("groq", self.groq_text_model, self.groq_api_key),
                                     ("gemini", self.gemini_vision_model, self.gemini_api_key)):
            if key and (not model.startswith(provider + "/") or not model.removeprefix(provider + "/").strip()):
                raise ValueError(f"Set the {provider} model with its provider prefix.")
        return self

    @property
    def hosts(self) -> list[str]:
        return [host.strip() for host in self.trusted_hosts.split(",") if host.strip()]

    @property
    def origins(self):
        return [value.strip() for value in self.web_origins.split(",") if value.strip()]

    @property
    def web_origin(self):
        return self.origins[0]

    @property
    def semantic(self) -> bool:
        return bool(self.pinecone_api_key.get_secret_value() and self.pinecone_index_host)


settings = Settings()
