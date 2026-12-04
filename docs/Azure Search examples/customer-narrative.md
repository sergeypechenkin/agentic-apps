# Page numbers in your Foundry IQ knowledge base over SharePoint

Draft narrative for the customer. Microsoft documentation links are given for each point. Test results come from our own pilot, not from Microsoft documentation, and are marked as such.

## 1. What we saw in the JSON you sent

**Knowledge base `enquiry-kb`**
- One knowledge source: `matter-docs-sp-ks`.
- Output mode `extractiveData`: retrieval returns the matching chunks and their fields, without a written answer. The chat model (`gpt-4.1-mini`) is used for query planning, so `answerInstructions` is empty and has no effect in this mode.
- Detailed `retrievalInstructions` (site folders, abbreviations, date formats) that ask for the path of a document to be used in results.
- The model connection uses an API key (`apiKey`, `authIdentity: null`).
- Reference: [Create a knowledge base](https://learn.microsoft.com/en-us/azure/search/agentic-retrieval-how-to-create-knowledge-base).

**Knowledge source `matter-docs-sp-ks`**
- `kind: indexedSharePoint`, library `defaultSiteLibrary`, `networkAccessMode: public`, no permission options (`ingestionPermissionOptions: []`).
- `contentExtractionMode: minimal`, with an embedding model (`text-embedding-3-large`, API key).
- A `createdResources` block: data source, skillset, indexer and index, all named `matter-docs-sp-ks-*`.
- Reference: [Create a SharePoint (indexed) knowledge source](https://learn.microsoft.com/en-us/azure/search/agentic-knowledge-source-how-to-sharepoint-indexed).

**Reading of this:** the knowledge source created the whole indexing pipeline for you from a template. That is what "the index is created automatically" means, and why you had no chance to define the index.

## 2. What is missing

- **Page numbers.** Retrieval returns text and a document location, but no page.
- **Your added fields.** The file name and path fields you added to the index or indexer come back empty.
- **Not visible in what you sent:** the generated skillset and index definitions, a sample retrieval response, and any sync schedule (none appears in the knowledge source JSON, so how often it refreshes is unknown to us).

## 3. Why this happened

1. **The generated pipeline follows a fixed template.** Microsoft documents that its objects are generated from a fixed template, that names can't be changed, and that they should not be edited because changes can break the pipeline ([Review the generated objects](https://learn.microsoft.com/en-us/azure/search/agentic-knowledge-source-how-to-sharepoint-indexed)).
2. **The template has no page field.** Microsoft does not publish the field list of the generated index. In our own test of the equivalent Blob knowledge source, the index held chunk text, a vector and the document URL, with no page field, and the text could span several pages. Please check the field list of `matter-docs-sp-ks-index` in the Azure portal to confirm that yours is the same.
3. **Retrieval returns only the fields the source exposes** ([Retrieve from a knowledge base](https://learn.microsoft.com/en-us/azure/search/agentic-retrieval-how-to-retrieve)). Fields you added by hand are not filled by the generated skillset, so they stay empty.
4. **Pages need a layout-aware skill.** With `minimal` extraction the text is read and split with no layout analysis. Page numbers come from a skill such as the [Document Layout skill](https://learn.microsoft.com/en-us/azure/search/cognitive-search-skill-document-intelligence-layout), which reports `locationMetadata.pageNumber` per chunk. We could not see your skillset, so we can't say whether it has such a skill, but even if it did, the template would not copy the page into a field the knowledge source returns.

So adding fields by hand cannot work: nothing in the generated pipeline produces a page, and the template is not meant to be changed.

## 4. What we tested (our pilot, not Microsoft documentation)

We built the alternative against a SharePoint Online library in a test tenant and ran it end to end.

| Step | Result |
|---|---|
| SharePoint indexer with the Document Layout skill, `allowSkillsetToReadFileData: true` | The indexer passed the SharePoint files to the skill. No copy to Blob Storage and no custom code were needed. |
| Index projections, one record per chunk with `page`, `file_name`, `file_url` | 3 PDFs gave 10 records, one per page, with the right page numbers. Chunks never cross a page. |
| `searchIndex` knowledge source with those fields in `sourceDataFields` | Retrieval references returned `file_name`, `file_url` and `page`. A rule on page 3 of a 4-page file came back as `page = 3`. |
| New document added in SharePoint | It became searchable after the next indexer run, and the agent cited it with the right page and a SharePoint link. |
| Blob and SharePoint sources together in one knowledge base | Works: the agent searches both and cites each with its file and page. |

Lessons from building the agent on top:
- The agent must be told to copy `file_url`, `page` and a short verbatim quote from the retrieved record. The model sometimes leaves a field out, mis-copies a path or lists the same page twice.
- We verify every citation against the indexed pages before showing it, and show each page once. A citation we can't verify is dropped, and a refusal is shown instead of an unverified answer.
- Page numbers are PDF page positions, not the printed numbers on the sheets.

**Not tested yet:** edits, renames and deletions of SharePoint files, non-PDF formats, and permissions per user.

## 5. What to do

Build the new pipeline next to the existing one. Do not edit the generated objects.

1. **Index.** Create your own index with `chunk_id` (key), `parent_id`, `content`, `content_vector`, `file_name`, `file_url` and `page` (`Edm.Int32`), all retrievable, plus a vector profile and, if you want reranking, a semantic configuration. Create it first, because the skillset writes into it ([Create an index](https://learn.microsoft.com/en-us/azure/search/search-how-to-load-search-index)).
2. **Data source.** Add a SharePoint Online data source for the same library. It can reuse your Entra app. Application permissions need `Files.Read.All` and `Sites.Read.All` with admin consent ([SharePoint indexer](https://learn.microsoft.com/en-us/azure/search/search-how-to-index-sharepoint-online)).
3. **Skillset.** Add the Document Layout skill (`outputFormat: text`, `extractionOptions: ["locationMetadata"]`), an embedding skill and index projections. Map `locationMetadata.pageNumber` to `page`, `metadata_spo_item_name` to `file_name` and `metadata_spo_item_weburi` to `file_url` ([Define a skillset](https://learn.microsoft.com/en-us/azure/search/cognitive-search-defining-skillset), [Chunk by document layout](https://learn.microsoft.com/en-us/azure/search/search-how-to-semantic-chunking), [Index projections](https://learn.microsoft.com/en-us/azure/search/search-how-to-define-index-projections)).
4. **Indexer.** Connect the data source, index and skillset. Set `allowSkillsetToReadFileData: true` and `indexedFileNameExtensions`, and add a schedule ([Indexer overview](https://learn.microsoft.com/en-us/azure/search/search-indexer-overview), [Schedule indexers](https://learn.microsoft.com/en-us/azure/search/search-howto-schedule-indexers)).
5. **Knowledge source.** Create a `searchIndex` knowledge source on the index, with `file_name`, `file_url`, `page` and `content` in `sourceDataFields` ([Create a search index knowledge source](https://learn.microsoft.com/en-us/azure/search/agentic-knowledge-source-how-to-search-index)).
6. **Knowledge base.** Replace `matter-docs-sp-ks` with the new source in `enquiry-kb`. Your retrieval instructions can stay. Add to the agent instructions that each answer must cite `file_name`, `file_url` and `page` from the retrieved record. Retire the old source after you verify the new one.
7. **Verify.** Check a set of questions where you know the page. Confirm that the page and link are right, and that renamed or deleted files behave as you expect.

One Search service can hold both pipelines side by side, so you can test this without touching the current setup.

## 6. Things to plan for

- **Preview.** The SharePoint indexer and the layout skill are preview features, with no SLA ([SharePoint indexer](https://learn.microsoft.com/en-us/azure/search/search-how-to-index-sharepoint-online)).
- **Cost.** Document Layout is billed per page after the free tier ([attach a Foundry resource](https://learn.microsoft.com/en-us/azure/search/cognitive-search-attach-cognitive-services)).
- **Updates and deletions.** Microsoft documents that the SharePoint indexer picks up changes and deletions on each run. Choose a schedule for the freshness you need, and monitor failures ([run and reset](https://learn.microsoft.com/en-us/azure/search/search-howto-run-reset-indexers), [monitor indexers](https://learn.microsoft.com/en-us/azure/search/search-howto-monitor-indexers)). Changing the skillset or schema means reprocessing or a new index ([reindex](https://learn.microsoft.com/en-us/azure/search/search-howto-reindex)).
- **Security.** The indexer sees what its app can read, not what each user can read. For per-user access, look at ACL ingestion in the SharePoint indexer documentation. We also recommend keyless (managed identity) access for the models instead of the API keys in your JSON.
- **Agent behaviour.** Keep a verification step in your application for citations, as described above.

Our example scripts and definitions are in the attached folder `Azure Search examples` (`current-config` is the live export of our two pipelines, `sharepoint-tested` the scripts).

