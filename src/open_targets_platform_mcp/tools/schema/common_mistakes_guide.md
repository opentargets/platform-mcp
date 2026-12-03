# GRAPHQL VARIABLE DECLARATION REQUIREMENT

When using variables in your query, you MUST declare them in the operation definition.
Queries with undeclared variables will fail.

✅ CORRECT format (variables declared):
    query($ensemblId: String!) {
        target(ensemblId: $ensemblId) {
            approvedSymbol
            approvedName
        }
    }
    variables: {"ensemblId": "ENSG00000139618"}

❌ INCORRECT format (variables NOT declared - WILL FAIL):
    query {
        target(ensemblId: $ensemblId) {
            approvedSymbol
        }
    }

Alternatively, you can inline the values directly (no variables needed):
    query {
        target(ensemblId: "ENSG00000139618") {
            approvedSymbol
            approvedName
        }
    }

# COMMON MISTAKES TO AVOID

## 1. Wrong argument names for root queries (use specific ID parameter, NOT generic "id"):
   ❌ target(id: "ENSG...")           →  ✅ target(ensemblId: "ENSG...")
   ❌ disease(id: "MONDO_...")        →  ✅ disease(efoId: "MONDO_...")  (efoId takes MONDO and EFO IDs)
   ❌ variant(id: "1_123_A_G")        →  ✅ variant(variantId: "1_123_A_G")
   ❌ drug(id: "CHEMBL...")           →  ✅ drug(chemblId: "CHEMBL...")

## 2. Wrong field names:
   ❌ target { symbol }               →  ✅ target { approvedSymbol }
   ❌ target { name }                 →  ✅ target { approvedName }
   ❌ drug { chemblId }               →  ✅ drug { id }  (chemblId IS the id)
   ❌ study { studyId }               →  ✅ study { id }  (studyId IS the id)
   ❌ variant { id }                  →  ✅ variant { variantId }
   ❌ credibleSet { studyLocusId }    →  ✅ credibleSet { credibleSetId }

## 3. Non-existent root queries:
   ❌ variantInfo(...)                →  ✅ variant(variantId: ...)
   ❌ target { knownDrugs }           →  ✅ target { drugAndClinicalCandidates(page: {index: 0, size: 10}) { count rows { drug { id name } maxClinicalStage } } }
   ❌ disease { knownDrugs }          →  ✅ disease { drugAndClinicalCandidates(page: {index: 0, size: 10}) { count rows { drug { id name } maxClinicalStage } } }

## 4. Fields requiring subselections (cannot query scalar-style):
   ❌ target { proteinIds }           →  ✅ target { proteinIds { id source } }
   ❌ target { synonyms }             →  ✅ target { synonyms { label source } }
   ❌ disease { synonyms }            →  ✅ disease { synonyms { terms } }

## 5. Pagination, lists and enum arguments:
   Lists are pages: pass page: {index, size} (size defaults to 10, increase index for the next page) and read count and rows. There is no cursor.
   ❌ evidences(size: 5, cursor: null)  →  ✅ evidences(page: {index: 0, size: 5}) { count rows { id score } }
   ❌ query($page: Pagination)          →  ✅ query($page: Page!)
   ❌ targets(ensemblIds: [...]) { id } →  ✅ targets(ensemblIds: [...]) { count rows { id approvedSymbol } }
   ❌ studies(studyId: "GCST...")       →  ✅ studies(studyIds: ["GCST..."]) { count rows { id } }
   ❌ datasourceIds: ["europepmc"]      →  ✅ datasourceIds: [europepmc]  (enum value, unquoted inline; a JSON string in variables)
   For a single datasource, prefer the faster evidenceViews, which take sort and search arguments:
   ✅ disease(efoId: "MONDO_0004979") { evidenceViews(ensemblIds: ["ENSG00000169194"]) { europePmc(page: {index: 0, size: 5}) { count rows { id score } } } }

## 6. Association arguments (associatedTargets / associatedDiseases):
   ❌ orderByScore: "score"           →  ✅ sort: {key: "score", direction: DESCENDING}  (key can also be a datasource id)
   ❌ enableIndirect: true            →  ✅ indirectWeight: 1  (weight from 0 to 1 given to indirect evidence)
   ❌ datasources: [{id: "europepmc", weight: 0, propagate: true, required: false}]
      →  ✅ datasourcePolicyOverrides: [{id: europepmc, policy: {weight: 0, propagate: true, required: false}}]

# WORKING EXAMPLES

## Example 1 - Target query showing correct argument (ensemblId) and field names (approvedSymbol):
    query {
        target(ensemblId: "ENSG00000141510") {
            approvedSymbol
            approvedName
            biotype
        }
    }

## Example 2 - Drug query showing that "id" field returns the ChEMBL ID (don't use chemblId field):
    query {
        drug(chemblId: "CHEMBL1201583") {
            id
            name
            maximumClinicalStage
        }
    }

## Example 3 - Disease query showing correct argument (efoId) and offset pagination with associatedTargets:
    query {
        disease(efoId: "MONDO_0004992") {
            id
            name
            associatedTargets(page: {index: 0, size: 10}) {
                count
                rows {
                    target { approvedSymbol }
                    score
                }
            }
        }
    }

## Example 4 - Variant query showing correct argument (variantId) instead of wrong "id" or "variantInfo":
    query {
        variant(variantId: "19_44908822_C_T") {
            variantId
            rsIds
            mostSevereConsequence { id label }
        }
    }

## Example 5 - Target query showing fields that require subselections (proteinIds, synonyms):
    query {
        target(ensemblId: "ENSG00000141510") {
            approvedSymbol
            proteinIds { id source }
            synonyms { label source }
        }
    }