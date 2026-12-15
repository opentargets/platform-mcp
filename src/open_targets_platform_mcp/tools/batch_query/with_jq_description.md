Execute the same GraphQL query multiple times with different variable sets.

Use this tool instead of the regular query tool when you need to run the same query
repeatedly with different arguments (e.g., querying multiple drugs, targets, or diseases).

WORKFLOW - Follow these steps in order:

Step 1: RESOLVE IDENTIFIERS
    If user provides common names (gene symbols, disease names, drug names),
    use `search_entities` tool FIRST to convert them to standardized IDs:

    - Targets/Genes: "BRCA1", "BRCA2" -> ENSEMBL IDs "ENSG00000012048", "ENSG00000139618"
    - Diseases: "breast cancer" -> EFO/MONDO ID "MONDO_0007254"
    - Drugs: "aspirin", "ibuprofen" -> ChEMBL IDs "CHEMBL25", "CHEMBL521"
    - Variants: Use "chr_pos_ref_alt" format or rsIDs

    Example: search_entities(query_strings=["BRCA1", "BRCA2"])

Step 2: LEARN QUERY STRUCTURE
    Call `get_open_targets_graphql_schema` with relevant categories to retrieve
    the schema subset needed for your query. Select categories that cover the
    data domains you need - BE INCLUSIVE (it's better to include extra categories
    than to miss required types).

    Example: For a query about drug mechanisms and safety:
    get_open_targets_graphql_schema(categories=["drug-mechanisms", "drug-safety"])

    Study the returned schema to understand available types, fields, and their
    relationships, then construct a GraphQL query that fetches the information
    the user needs.

    FALLBACK: If you encounter errors or need detailed information about specific
    types, use `get_type_dependencies` sparingly to explore type relationships.
    This tool provides exhaustive type dependency information but should only be
    used when category-based retrieval is insufficient.

Step 3: CONSTRUCT BATCH QUERY WITH JQ FILTER
    Build GraphQL query and variables_list using:
    - Standardized IDs from Step 1 (REQUIRED)
    - Query patterns from Step 2
    - Follow the "COMMON MISTAKES TO AVOID" guidance in the schema output
    - jq filter for targeted information extraction

    JQ FILTER REQUIREMENT:
    When you're after specific information, ALWAYS include a jq_filter to return
    ONLY the requested fields. This achieves parsimony by reducing token consumption
    and response size. Never return the full API response when only specific fields
    are needed.

    The jq filter is applied server-side to each query result before responses
    are returned, extracting only the relevant data and discarding unnecessary fields.

    The jq expression runs on each response's `data` object, so its root keys are
    the top-level fields of your query: `query { target(...) { ... } }` is filtered
    with `.target...`, NOT `.data.target...`.

Step 4: EXECUTE
    Call this tool with query_string, variables_list, key_field, and jq_filter.

REQUIRED IDENTIFIER FORMATS:
- Targets/Genes: ENSEMBL IDs (e.g., "ENSG00000139618")
- Diseases: MONDO IDs for most diseases (e.g., "MONDO_0007254"), EFO IDs for traits and measurements (e.g., "EFO_0004340")
- Drugs: ChEMBL IDs (e.g., "CHEMBL1201583")
- Variants: "chr_pos_ref_alt" format (e.g., "19_44908822_C_T") or rsIDs (e.g., "rs7412")
- Studies: Study IDs (e.g., "GCST90002357")
- Credible Sets: Study Locus IDs (e.g., "7d68cc9c70351c9dbd2a2c0c145e555d")