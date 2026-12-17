"""The one place that knows model backends by name.

Everything else asks a built adapter for its ``ModelCapabilities`` or reads
``structured_routing``. Adding a backend means adding an entry here and running the model
evaluation (``scripts/eval_live.py``) against it.
"""

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial

from healthops.assistant.model import OllamaChatModel, OpenAICompatibleChatModel, VLLMChatModel
from healthops.config import Settings


@dataclass(frozen=True)
class Provider:
    # Returns the adapter class (or a partial of it) for these settings.
    adapter: Callable[[Settings], Callable]
    # Hosted providers receive prompts and tool results, so they serve synthetic data only.
    hosted: bool = False
    # False when the endpoint comes from other settings (the Vertex project).
    needs_base_url: bool = True
    # Default for structured_routing when assistant_structured_routing is unset.
    structured_by_default: bool = False


def _vertex(settings: Settings):
    from healthops.assistant.vertex import VertexChatModel

    if not settings.vertex_project:
        raise ValueError("The vertex backend requires vertex_project")
    return partial(
        VertexChatModel, project=settings.vertex_project, location=settings.vertex_location
    )


PROVIDERS = {
    "ollama": Provider(lambda settings: OllamaChatModel),
    "openai_compatible": Provider(lambda settings: OpenAICompatibleChatModel),
    "vllm": Provider(lambda settings: VLLMChatModel),
    "vertex": Provider(_vertex, hosted=True, needs_base_url=False, structured_by_default=True),
}


def adapter(settings: Settings, backend: str, setting="assistant_model_backend") -> Callable:
    """The adapter constructor for a backend, after the data-mode check."""
    found = PROVIDERS.get(backend)
    if found is None:
        raise ValueError(f"unknown {setting} {backend!r}")
    if found.hosted and settings.data_mode != "synthetic":
        raise ValueError(
            f"The {backend} backend is a hosted provider; it serves synthetic data only"
        )
    return found.adapter(settings)


def configured(settings: Settings) -> bool:
    """Whether settings name a main model endpoint at all."""
    found = PROVIDERS.get(settings.assistant_model_backend)
    if settings.assistant_model_base_url:
        return True
    return found is not None and not found.needs_base_url


def structured_routing(settings: Settings) -> bool:
    """Whether the model-led pipeline runs: model journal intake, the structured router, the
    single-call answer paths and the Deep Agents analysis. Otherwise requests take the
    offline journal grammar and the general tool loop."""
    if settings.assistant_structured_routing is not None:
        return settings.assistant_structured_routing
    found = PROVIDERS.get(settings.assistant_model_backend)
    return configured(settings) and found is not None and found.structured_by_default


def deterministic_reconciliation(settings: Settings) -> bool:
    """Use the server's verified plan for eligible synthetic device comparisons."""
    return (
        settings.data_mode == "synthetic"
        and settings.assistant_model_backend == "vertex"
        and settings.assistant_model_name.startswith("google/gemini-")
        and structured_routing(settings)
    )
