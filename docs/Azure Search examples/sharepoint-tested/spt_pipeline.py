"""SharePoint indexer + Document Layout skill test (separate spt-* objects; does not touch the pilot pipeline)."""
import json, os, sys, time
import requests
from azure.identity import DefaultAzureCredential

API = "2026-05-01-preview"
SEARCH = os.environ["SEARCH_NAME"]
EP = f"https://{SEARCH}.search.windows.net"
TENANT = os.environ["SP_TENANT"]
SITE = os.environ["SP_SITE"]
APP_ID = os.environ["SP_APP_ID"]
APP_SECRET = os.environ["SP_APP_SECRET"]
ACCOUNT = os.environ["FOUNDRY_ACCOUNT_URL"]  # https://<name>.services.ai.azure.com
AOAI = ACCOUNT.replace("services.ai.azure.com", "openai.azure.com")
MODE = sys.argv[1] if len(sys.argv) > 1 else "filedata"
EMBED, DIMS = "text-embedding-3-small", 1536

cred = DefaultAzureCredential()


def call(method, path, body=None, ok=(200, 201, 204)):
    tok = cred.get_token("https://search.azure.com/.default").token
    r = requests.request(method, f"{EP}/{path}?api-version={API}", headers={"Authorization": "Bearer " + tok, "Content-Type": "application/json"}, json=body, timeout=180)
    if r.status_code not in ok:
        print("ERROR", method, path, r.status_code, r.text[:1500])
        sys.exit(1)
    return r.json() if r.content else {}


datasource = {
    "name": "spt-sharepoint",
    "type": "sharepoint",
    "credentials": {"connectionString": f"SharePointOnlineEndpoint={SITE};ApplicationId={APP_ID};ApplicationSecret={APP_SECRET};TenantId={TENANT}"},
    "container": {"name": "defaultSiteLibrary", "query": None},
}
index = {
    "name": "spt-index",
    "fields": [
        {"name": "chunk_id", "type": "Edm.String", "key": True, "searchable": True, "analyzer": "keyword", "sortable": True},
        {"name": "parent_id", "type": "Edm.String", "filterable": True, "retrievable": True},
        {"name": "content", "type": "Edm.String", "searchable": True, "retrievable": True},
        {"name": "content_vector", "type": "Collection(Edm.Single)", "searchable": True, "retrievable": False, "dimensions": DIMS, "vectorSearchProfile": "p"},
        {"name": "file_name", "type": "Edm.String", "filterable": True, "retrievable": True},
        {"name": "file_url", "type": "Edm.String", "filterable": True, "retrievable": True},
        {"name": "page", "type": "Edm.Int32", "filterable": True, "retrievable": True},
    ],
    "vectorSearch": {
        "algorithms": [{"name": "h", "kind": "hnsw"}],
        "profiles": [{"name": "p", "algorithm": "h"}],
    },
}
layout_input = {"name": "file_data", "source": "/document/file_data"}
skills = [
    {
        "@odata.type": "#Microsoft.Skills.Util.DocumentIntelligenceLayoutSkill",
        "name": "layout", "context": "/document", "outputMode": "oneToMany", "outputFormat": "text",
        "extractionOptions": ["locationMetadata"],
        "chunkingProperties": {"unit": "characters", "maximumLength": 2000, "overlapLength": 200},
        "inputs": [layout_input],
        "outputs": [{"name": "text_sections", "targetName": "text_sections"}],
    },
    {
        "@odata.type": "#Microsoft.Skills.Text.AzureOpenAIEmbeddingSkill",
        "name": "embed", "context": "/document/text_sections/*",
        "resourceUri": AOAI, "deploymentId": EMBED, "modelName": EMBED, "dimensions": DIMS,
        "inputs": [{"name": "text", "source": "/document/text_sections/*/content"}],
        "outputs": [{"name": "embedding", "targetName": "content_vector"}],
    },
]
skillset = {
    "name": "spt-skillset",
    "skills": skills,
    "cognitiveServices": {"@odata.type": "#Microsoft.Azure.Search.AIServicesByIdentity", "subdomainUrl": ACCOUNT, "identity": None},
    "indexProjections": {
        "selectors": [{
            "targetIndexName": "spt-index", "parentKeyFieldName": "parent_id", "sourceContext": "/document/text_sections/*",
            "mappings": [
                {"name": "content", "source": "/document/text_sections/*/content"},
                {"name": "content_vector", "source": "/document/text_sections/*/content_vector"},
                {"name": "page", "source": "/document/text_sections/*/locationMetadata/pageNumber"},
                {"name": "file_name", "source": "/document/metadata_spo_item_name"},
                {"name": "file_url", "source": "/document/metadata_spo_item_weburi"},
            ],
        }],
        "parameters": {"projectionMode": "skipIndexingParentDocuments"},
    },
}
indexer = {
    "name": "spt-indexer", "dataSourceName": "spt-sharepoint", "targetIndexName": "spt-index", "skillsetName": "spt-skillset",
    "parameters": {"batchSize": 1, "configuration": {"indexedFileNameExtensions": ".pdf", "dataToExtract": "contentAndMetadata", "allowSkillsetToReadFileData": True}},
}

if MODE == "cleanup":
    h = {"Authorization": "Bearer " + cred.get_token("https://search.azure.com/.default").token}
    for p in ("knowledgebases/spt-kb", "knowledgesources/spt-ks", "indexers/spt-indexer", "skillsets/spt-skillset", "indexes/spt-index", "datasources/spt-sharepoint"):
        requests.delete(f"{EP}/{p}?api-version={API}", headers=h)
    print("cleaned")
    sys.exit(0)

call("PUT", "datasources/spt-sharepoint", datasource)
call("PUT", "indexes/spt-index", index)
call("PUT", "skillsets/spt-skillset", skillset)
call("PUT", "indexers/spt-indexer", indexer)
print("objects created; waiting for the indexer")
for _ in range(60):
    st = call("GET", "indexers/spt-indexer/status")
    last = st.get("lastResult") or {}
    if last.get("endTime") and last.get("status") in ("success", "transientFailure", "persistentFailure"):
        print("status:", last["status"], "processed", last.get("itemsProcessed"), "failed", last.get("itemsFailed"))
        for e in (last.get("errors") or [])[:5]:
            print(" error:", json.dumps(e)[:700])
        for w in (last.get("warnings") or [])[:3]:
            print(" warn:", json.dumps(w)[:400])
        break
    time.sleep(15)
cnt = requests.get(f"{EP}/indexes/spt-index/docs/$count?api-version={API}", headers={"Authorization": "Bearer " + cred.get_token("https://search.azure.com/.default").token}).text
print("index count:", cnt)
d = call("POST", "indexes/spt-index/docs/search", {"search": "*", "top": 20, "select": "file_name,page,file_url"})
for v in d["value"]:
    print(v["file_name"], v["page"], v["file_url"])
