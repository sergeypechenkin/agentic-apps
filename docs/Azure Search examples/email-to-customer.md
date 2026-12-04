# Email draft to the customer

**Subject:** Page numbers in retrieval results: why they are missing and how to get them

Hi <name>,

Thank you for the knowledge base and knowledge source JSON. They explain why page numbers (and the file name and path fields you added) are not coming back.

**What we found**
- Your knowledge source `matter-docs-sp-ks` is an *indexed SharePoint* source. When it was created, Azure AI Search generated the data source, skillset, indexer and index (`matter-docs-sp-ks-*`) from a fixed template. Microsoft documents that these objects should not be edited, because changes can break the pipeline.
- The generated index has a fixed schema built for chunk text, vectors and the document URL. It has no page field, so adding fields by hand does not help: the template's skillset never fills them, and retrieval only returns the fields the source exposes.
- The knowledge source is set to `contentExtractionMode: minimal`, so the generated skillset only extracts and splits the text. Document structure (pages) needs a layout-aware skill: the Document Layout skill or the Azure Content Understanding skill. Please send the JSON of `matter-docs-sp-ks-skillset` so we can confirm which skills it contains.

**What we recommend** (build next to the existing setup, do not edit it):
1. **Index:** create your own index with `chunk_id` (key), `parent_id`, `content`, `content_vector`, `file_name`, `file_url` and `page` (`Edm.Int32`). All fields you want returned must be retrievable. Create it first, because the skillset projects into it.
2. **Data source:** create a new SharePoint Online indexer data source for the same library. It can reuse the same Entra app and permissions.
3. **Skillset:** add the Document Layout skill with `outputFormat=text` and `extractionOptions` including `locationMetadata`, so each chunk has `locationMetadata.pageNumber` (chunks do not cross a page). Add your embedding skill, and index projections that map the page number to `page` and the file name and URL to `file_name` and `file_url`.
4. **Indexer:** connect the data source, index and skillset, and set a schedule.
5. **Knowledge source:** create a `searchIndex` knowledge source on that index, with `file_name`, `file_url`, `page` and `content` in `sourceDataFields`.
6. **Knowledge base:** replace `matter-docs-sp-ks` with the new source in the existing knowledge base. The retrieval instructions can stay. Retire the old generated source once the new one is verified.

**Verified by us against SharePoint Online**
- We built exactly this pipeline against a SharePoint Online document library (application permissions `Files.Read.All` and `Sites.Read.All` with a client secret). The SharePoint indexer with `allowSkillsetToReadFileData: true` passes the file to the Document Layout skill, so no Blob copy and no custom skill are needed. Three PDFs produced one index record per page, and a knowledge base retrieval returned `file_name`, `file_url` and `page` for each reference (for example the rule on page 3 of a 4-page test document came back with `page = 3`).
- Practical notes: the SharePoint file name and URL come from `metadata_spo_item_name` and `metadata_spo_item_weburi`; set `indexedFileNameExtensions` to the formats you want; the indexer keeps handling updates and deletions in SharePoint.
- The SharePoint indexer and the layout skills are preview features, and layout analysis is billed per page after the free tier.

We attach the scripts and definitions we used (SharePoint pipeline and knowledge base test), plus our Blob-based pilot definitions for reference.

Happy to walk through this in our next session.

Best regards,
<name>

