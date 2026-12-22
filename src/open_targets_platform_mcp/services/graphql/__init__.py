"""Public surface of the GraphQL service tier.

The dependency arrow runs domain <- render <- schema service.
"""

from open_targets_platform_mcp.services.graphql.domain.categories import category_summaries
from open_targets_platform_mcp.services.graphql.executor import (
    GraphQLExecutor,
    SessionGraphQLExecutor,
)
from open_targets_platform_mcp.services.graphql.schema_service import SchemaService

__all__ = [
    "GraphQLExecutor",
    "SchemaService",
    "SessionGraphQLExecutor",
    "category_summaries",
]
