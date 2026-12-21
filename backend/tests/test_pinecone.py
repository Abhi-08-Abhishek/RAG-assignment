"""Keep the actual Pinecone SDK in this test. No network traffic or credentials."""
import json
from uuid import uuid4

from pydantic import SecretStr
from urllib3 import HTTPResponse, PoolManager

from app.core.config import settings
from app.services import vector_store as store


def test_sdk_requests(monkeypatch):
    owner, key = uuid4(), uuid4()
    calls = []
    monkeypatch.setattr(settings, "pinecone_api_key", SecretStr("unit-test-only"))
    monkeypatch.setattr(settings, "pinecone_index_host", "test.pinecone.io")

    def transport(self, method, url, **kwargs):
        if method == "GET" and "/fetch" in url:
            result = {"vectors": {str(key): {"id": str(key), "values": [0.3]}}, "namespace": store.namespace(owner)}
            return HTTPResponse(body=json.dumps(result).encode(), status=200, headers={"Content-Type": "application/json"})
        data = json.loads(kwargs["body"])
        calls.append(data)
        if url.endswith("/embed"):
            result = {"vector_type": "dense", "model": data["model"], "usage": {"total_tokens": 2},
                      "data": [{"vector_type": "dense", "values": [0.3] * settings.pinecone_dimension}]}
        elif url.endswith("/upsert"):
            result = {"upsertedCount": 1}
        elif url.endswith("/query"):
            result = {"matches": [{"id": str(key), "score": 0.8}], "namespace": data["namespace"]}
        else:
            assert url.endswith("/delete")
            result = {}
        return HTTPResponse(body=json.dumps(result).encode(), status=200, headers={"Content-Type": "application/json"})

    monkeypatch.setattr(PoolManager, "request", transport)
    try:
        store.save(owner, key, "Focus on flight punctuality.")
        assert store.search(owner, "On time departures?") == [key]
        store.remove(owner, key)
        passage, write, query, lookup, delete = calls
        assert passage["parameters"]["input_type"] == "passage"
        assert query["parameters"]["input_type"] == "query"
        assert write["namespace"] == lookup["namespace"] == delete["namespace"] == store.namespace(owner)
        assert delete["ids"] == [str(key)]
        assert "punctuality" not in str(write)
        assert len(write["vectors"][0]["values"]) == settings.pinecone_dimension
    finally:
        store.client.cache_clear()
        store.index.cache_clear()
