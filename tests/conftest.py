import json

import pytest

from maintbot.config import Config
from maintbot.embedder import Embedder
from maintbot.knowledge import load_knowledge
from maintbot.retrieval import Retriever
from maintbot.web import create_app


class FakeLLM:
    """Yields scripted items; an exception in the script is raised."""

    name = "fake"

    def __init__(self, *script, supports_web=False):
        self.script = script
        self.supports_web = supports_web
        self.calls = []

    def stream(self, system, messages, web=False):
        self.calls.append({"system": system, "messages": messages, "web": web})
        for item in self.script:
            if isinstance(item, Exception):
                raise item
            yield item


@pytest.fixture(scope="session")
def config(tmp_path_factory):
    return Config(cache_dir=tmp_path_factory.mktemp("cache"))


@pytest.fixture(scope="session")
def retriever(config):
    return Retriever(load_knowledge(config.knowledge_dir), Embedder(config.model_dir), config.cache_dir)


@pytest.fixture
def client_for(config):
    def make(llm=None, settings=config):
        return create_app(settings, llm=llm).test_client()

    return make


@pytest.fixture
def ask():
    def send(client, *contents, **extra):
        roles = ("user", "assistant")
        messages = [{"role": roles[i % 2], "content": c} for i, c in enumerate(contents)]
        response = client.post("/api/chat", json={"messages": messages, **extra})
        events = []
        for block in response.get_data(as_text=True).strip().split("\n\n"):
            event, data = block.split("\n", 1)
            events.append((event.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
        return events

    return send
