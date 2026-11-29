"""Graph connections retain TLS verification when adding public CA roots."""

import ssl
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pydantic import SecretStr

from app.graph import create_graph_driver


@pytest.mark.parametrize("scheme", ["neo4j+s", "bolt+s"])
def test_secure_graph_connections_verify_certificates_and_hostnames(scheme):
    """Verify custom CA trust retains certificate and hostname checks for secure URIs."""
    settings = SimpleNamespace(
        neo4j_uri=f"{scheme}://graph.example:7687?policy=read",
        neo4j_username="neo4j",
        neo4j_password=SecretStr("test-password"),
    )
    with patch("app.graph.GraphDatabase.driver") as factory:
        create_graph_driver(settings)
    uri = factory.call_args.args[0]
    context = factory.call_args.kwargs["ssl_context"]
    assert uri == f"{scheme.removesuffix('+s')}://graph.example:7687?policy=read"
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname is True
    assert context.cert_store_stats()["x509_ca"] > 0
    assert context.minimum_version >= ssl.TLSVersion.TLSv1_2


@pytest.mark.parametrize("scheme", ["neo4j", "bolt", "neo4j+ssc", "bolt+ssc"])
def test_other_graph_connection_modes_are_preserved(scheme):
    """Verify other URI schemes pass through without a custom SSL context."""
    settings = SimpleNamespace(
        neo4j_uri=f"{scheme}://localhost:7687",
        neo4j_username="neo4j",
        neo4j_password=SecretStr("test-password"),
    )
    with patch("app.graph.GraphDatabase.driver") as factory:
        create_graph_driver(settings)
    assert factory.call_args.args[0] == settings.neo4j_uri
    assert "ssl_context" not in factory.call_args.kwargs
