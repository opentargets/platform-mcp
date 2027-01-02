"""Public surface of the GraphQL concept: its services.

Tools import the services from here, and the composition root imports the
transport implementation alongside the protocol it satisfies. The fetched
schema is not among them — the schema service asks the transport for it.
"""

from open_targets_platform_mcp.services.graphql.schema_service import GraphQLSchemaService
from open_targets_platform_mcp.services.graphql.transport_service import (
    GraphQLSessionTransportService,
    GraphQLTransportService,
)

__all__ = [
    "GraphQLSchemaService",
    "GraphQLSessionTransportService",
    "GraphQLTransportService",
]
