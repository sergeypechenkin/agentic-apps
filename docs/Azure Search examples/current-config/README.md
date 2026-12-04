# Current Azure AI Search configuration (working example)

This is the live configuration of our pilot, exported from the running Azure AI Search service. Environment-specific values are replaced with placeholders (`<search-service>`, `<storage-account>`, `<foundry-resource>`, `<tenant>`, `<entra-app-id>`, `<tenant-id>`, `<subscription-id>`, `<resource-group>`), API keys are removed and the SharePoint client secret is shown as `<secret>`. All files are valid JSON for REST API version `2026-05-01-preview`. Read-only properties that the service adds (for example `null` defaults) are left in, so you can see the full object, but you can drop them when you create your own.

It shows **two pipelines that we built ourselves** (one for Blob Storage, one for SharePoint Online) feeding **one knowledge base**.

```
Blob container "policies" --> data source --> indexer --+--> skillset (Document Layout + embeddings) --> index "policies"    --> knowledge source "policies-ks"    --+
SharePoint library        --> data source --> indexer --+--> skillset (Document Layout + embeddings) --> index "policies-sp" --> knowledge source "policies-sp-ks" --+--> knowledge base "policies-kb"
```

## Files and what to look at

| File | What it is | Look at |
|---|---|---|
| `01-blob-datasource.json` | Blob data source (keyless, Search managed identity) | `container.query` = the `Policies` folder only, soft-delete detection policy |
| `02-blob-index.json` | Index, one record per page chunk | fields `page`, `file_name`, `file_url`, `content_vector`; vector profile; semantic configuration |
| `03-blob-skillset.json` | Document Layout skill, embedding skill, index projections | `extractionOptions: ["locationMetadata"]`, projection `page` from `locationMetadata/pageNumber`, keyless billing (`AIServicesByIdentity`) |
| `04-blob-indexer.json` | Indexer | `allowSkillsetToReadFileData: true`, schedule every 5 minutes |
| `05` to `08` | The same four objects for SharePoint Online | data source type `sharepoint`, `file_name` from `metadata_spo_item_name`, `file_url` from `metadata_spo_item_weburi`, `indexedFileNameExtensions: .pdf` |
| `09`, `10` | Knowledge sources of kind `searchIndex` | `sourceDataFields` lists exactly the fields returned to the agent |
| `11-knowledge-base.json` | Knowledge base with both sources | `answerSynthesis` output mode, answer instructions, chat model |

## How to create it (order matters)

The real dependencies are: the index and the skillset must exist before the indexer; the index must exist before the skillset; each knowledge source needs its index; the knowledge base needs its knowledge sources. The data source only has to exist before the indexer, so its position among the first three is free (our script `src/ingestion/provision_kb.py` creates it first, then the index).

1. Index (`02`, `06`). Microsoft's layout-chunking guide says that without the portal wizard the index must exist before you create the skillset or run the indexer, because the skillset's index projections write into it.
2. Data source (`01`, `05`).
3. Skillset (`03`, `07`).
4. Indexer (`04`, `08`). It starts running as soon as it is created (default behaviour), so create it last of the four. Check its status before moving on.
5. Knowledge sources (`09`, `10`), then the knowledge base (`11`).

Each is a `PUT` to `https://<search-service>.search.windows.net/<type>/<name>?api-version=2026-05-01-preview` (types: `indexes`, `datasources`, `skillsets`, `indexers`, `knowledgesources`, `knowledgebases`) with the file as the body. Authenticate with a Microsoft Entra token for `https://search.azure.com/.default` and the **Search Service Contributor** role. The scripts that created ours are in `../sharepoint-tested/` and in the repository (`src/ingestion/provision_kb.py`). The same objects can be created in the Azure portal (Search service: Data sources, Indexes, Skillsets, Indexers, Agentic retrieval), but a skillset with projections is much easier to review and repeat as JSON.

Before it works you also need:
- Search service managed identity with **Storage Blob Data Reader** (Blob), **Cognitive Services User** and **Cognitive Services OpenAI User** on the Foundry resource.
- For SharePoint: an Entra app with application permissions `Files.Read.All` and `Sites.Read.All` (admin consent) and its secret in the data source connection string ([SharePoint indexer prerequisites](https://learn.microsoft.com/en-us/azure/search/search-how-to-index-sharepoint-online)).
- An embedding model deployment in the Foundry resource (ours: `text-embedding-3-small`, 1536 dimensions). The index vector dimensions must match.

## Why we build these ourselves instead of using the generated pipeline

Short version: a generated knowledge source is a quick start with a fixed design. As soon as you need something the template doesn't produce, such as a page number, you own the pipeline.

1. **Microsoft documents three ways to fill an indexed knowledge source:** bring your own index (a `searchIndex` knowledge source wraps an existing index), upload files directly, or let the service generate an indexer pipeline (data source, skillset, indexer, index) from a blob container, SharePoint site and so on ([Knowledge sources overview](https://learn.microsoft.com/en-us/azure/search/agentic-knowledge-source-overview), [Create a search index knowledge source](https://learn.microsoft.com/en-us/azure/search/agentic-knowledge-source-how-to-search-index)). Our pipelines are the first way.
2. **The generated pipeline is a fixed template.** Its objects follow a template, their names can't be changed, and Microsoft advises not to edit them because that can break the pipeline ([Create a SharePoint (indexed) knowledge source, "Review the generated objects"](https://learn.microsoft.com/en-us/azure/search/agentic-knowledge-source-how-to-sharepoint-indexed)). So you can't add a skill or a field to it.
3. **Retrieval returns only the fields the source exposes.** For your own index you choose them with `sourceDataFields` ([Retrieve from a knowledge base](https://learn.microsoft.com/en-us/azure/search/agentic-retrieval-how-to-retrieve)).
4. **Page numbers come from a layout-aware skill** that reports `locationMetadata.pageNumber`, projected into an index field ([Document Layout skill](https://learn.microsoft.com/en-us/azure/search/cognitive-search-skill-document-intelligence-layout), [Chunk by document layout](https://learn.microsoft.com/en-us/azure/search/search-how-to-semantic-chunking), [Index projections](https://learn.microsoft.com/en-us/azure/search/search-how-to-define-index-projections)). Only your own skillset can do that.
5. **What Microsoft does not say:** it never states "you must build your own". The choice is ours: the generated source is fine when text and a document link are enough. We found no Microsoft page that lists the generated index fields, and our statement that the generated index has no page field comes from our own Blob test.

Other benefits we get from owning the pipeline: control over chunk size and overlap, keyless access to the models, deletion handling (Blob soft delete), the refresh schedule, and the ability to add a second source to the same knowledge base.

## Costs of owning it

You maintain the objects, rebuild the index when the schema changes, monitor indexer failures, and re-test when the preview APIs change. The SharePoint indexer and the layout skill are preview features, and Document Layout is billed per page after the free tier.

## How to create these objects: guides

| Topic | Guide |
|---|---|
| How indexers work, and how to create one | [Indexer overview](https://learn.microsoft.com/en-us/azure/search/search-indexer-overview), [Create an indexer](https://learn.microsoft.com/en-us/azure/search/search-howto-create-indexers) |
| Index schema | [Create an index](https://learn.microsoft.com/en-us/azure/search/search-how-to-load-search-index) |
| Skillsets | [Define a skillset](https://learn.microsoft.com/en-us/azure/search/cognitive-search-defining-skillset) |
| Page-aware chunking | [Document Layout skill](https://learn.microsoft.com/en-us/azure/search/cognitive-search-skill-document-intelligence-layout), [Chunk and vectorize by document layout](https://learn.microsoft.com/en-us/azure/search/search-how-to-semantic-chunking) |
| One document to many records | [Index projections](https://learn.microsoft.com/en-us/azure/search/search-how-to-define-index-projections) |
| SharePoint as a data source | [SharePoint indexer](https://learn.microsoft.com/en-us/azure/search/search-how-to-index-sharepoint-online) |
| Schedule, run and reset | [Schedule indexers](https://learn.microsoft.com/en-us/azure/search/search-howto-schedule-indexers), [Run or reset indexers](https://learn.microsoft.com/en-us/azure/search/search-howto-run-reset-indexers) |
| Skill billing without keys | [Attach a Foundry resource](https://learn.microsoft.com/en-us/azure/search/cognitive-search-attach-cognitive-services) |
| Keyless access | [Managed identities](https://learn.microsoft.com/en-us/azure/search/search-how-to-managed-identities), [Role-based access](https://learn.microsoft.com/en-us/azure/search/search-security-rbac) |
| Knowledge source and knowledge base | [Search index knowledge source](https://learn.microsoft.com/en-us/azure/search/agentic-knowledge-source-how-to-search-index), [Create a knowledge base](https://learn.microsoft.com/en-us/azure/search/agentic-retrieval-how-to-create-knowledge-base), [Retrieve](https://learn.microsoft.com/en-us/azure/search/agentic-retrieval-how-to-retrieve) |
| Service limits per tier | [Limits and quotas](https://learn.microsoft.com/en-us/azure/search/search-limits-quotas-capacity) |
