"""Parts of the app that tests use in the place of the real ones."""

import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from langfuse import Langfuse
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from konsultant_ai.answering.answer import Answerer
from konsultant_ai.config import Settings
from konsultant_ai.retrieval.chunking import Chunk


class NoSearch:
    async def chunks(self, question: str, documents: set[str]) -> list[Chunk]:
        raise AssertionError((question, documents))


class Traces:
    """The real Langfuse client, with the memory of the test in the place of the network."""

    def __init__(self) -> None:
        self._sent: InMemorySpanExporter = InMemorySpanExporter()
        # A key of its own: Langfuse keeps one client per public key.
        self.client: Langfuse = Langfuse(
            public_key=uuid.uuid4().hex, secret_key=uuid.uuid4().hex, span_exporter=self._sent
        )

    def steps(self) -> dict[str, dict[str, object]]:
        """What Langfuse would get, by the name of the step, in the order of their ends."""
        self.client.flush()
        return {span.name: dict(span.attributes or {}) for span in self._sent.get_finished_spans()}


# Not secrets: Langfuse wants some key even when it records nothing.
NO_TRACES = Langfuse(public_key="none", secret_key="none", tracing_enabled=False)  # noqa: S106


@asynccontextmanager
async def no_answerer(_settings: Settings) -> AsyncGenerator[Answerer]:
    """The app without the models of the search, which CI does not install."""
    yield Answerer(NoSearch(), [], [], NO_TRACES)
