"""Provision the Foundry IQ knowledge base on top of our own Azure AI Search indexer + skillset.

1. Upload the approved sample PDFs to Blob (SharePoint-style paths; swap-in point for a SharePoint data source).
2. Create the data source, index, skillset and indexer (all keyless, Search managed identity):
   - Document Layout skill extracts text per page and returns `locationMetadata.pageNumber`;
     chunks never cross a page, so every index record knows its page.
   - Azure OpenAI embedding skill vectorizes each chunk; index projections write one record per chunk.
   - Blob soft-delete detection removes deleted documents from the index; the indexer runs every 5 minutes.
   Only the `Policies/` folder is ingested, so `Restricted/` content never reaches the index.
3. Attach the index as a `searchIndex` knowledge source whose `sourceDataFields` expose file name, URL and page,
   then create the knowledge base (answerSynthesis) and store KB_MCP_ENDPOINT in the azd environment.

Auth is Entra ID only (DefaultAzureCredential). The search service identity needs Storage Blob Data Reader,
Cognitive Services User and Cognitive Services OpenAI User (granted in infra/modules/platform.bicep).
"""

import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from azure.identity import DefaultAzureCredential
from azure.storage.blob import BlobServiceClient

sys.path.insert(0, str(Path(__file__).parent))
from generate_pdfs import OUT, POLICIES, build  # noqa: E402

API = "2026-05-01-preview"
KS = "policies-ks"
KB = "policies-kb"
INDEX = "policies"
DATASOURCE = "policies-blob"
SKILLSET = "policies-skillset"
INDEXER = "policies-indexer"
SEM = "default-semantic-config"
VPROFILE = "policies-vector-profile"
CONTAINER = "policies"
FOLDER = "Policies"
EMBED_MODEL = "text-embedding-3-small"
EMBED_DIMS = 1536
SYNC_INTERVAL = "PT5M"
SP_DATASOURCE = "policies-sp"
SP_INDEX = "policies-sp"
SP_SKILLSET = "policies-sp-skillset"
SP_INDEXER = "policies-sp-indexer"
SP_KS = "policies-sp-ks"


def env(name: str) -> str:
    v = opt_env(name)
    if not v:
        sys.exit(f"ERROR: {name} is not set")
    return v


def opt_env(name: str) -> str:
    return os.environ.get(name, "").strip() or next((x.strip() for k, x in os.environ.items() if k.upper() == name), "")


class Search:
    def __init__(self, endpoint: str, cred) -> None:
        self.endpoint = endpoint.rstrip("/")
        self.cred = cred

    def _h(self) -> dict:
        tok = self.cred.get_token("https://search.azure.com/.default").token
        return {"Authorization": "Bearer " + tok, "Content-Type": "application/json"}

    def call(self, method: str, path: str, body: dict | None = None) -> dict:
        r = requests.request(method, f"{self.endpoint}/{path}?api-version={API}", headers=self._h(), json=body, timeout=180)
        if r.status_code not in (200, 201, 204):
            sys.exit(f"ERROR {method} {path}: {r.status_code} {r.text}")
        return r.json() if r.content else {}

    def get(self, path: str) -> requests.Response:
        return requests.get(f"{self.endpoint}/{path}?api-version={API}", headers=self._h(), timeout=60)

    def delete(self, path: str) -> None:
        requests.delete(f"{self.endpoint}/{path}?api-version={API}", headers=self._h(), timeout=180)


def definitions(storage_id: str, account: str, aoai: str) -> dict:
    datasource = {
        "name": DATASOURCE,
        "type": "azureblob",
        "credentials": {"connectionString": f"ResourceId={storage_id};"},
        "container": {"name": CONTAINER, "query": FOLDER},
        "dataDeletionDetectionPolicy": {"@odata.type": "#Microsoft.Azure.Search.NativeBlobSoftDeleteDeletionDetectionPolicy"},
    }
    index = {
        "name": INDEX,
        "fields": [
            {"name": "chunk_id", "type": "Edm.String", "key": True, "searchable": True, "analyzer": "keyword", "sortable": True},
            {"name": "parent_id", "type": "Edm.String", "filterable": True, "retrievable": True},
            {"name": "title", "type": "Edm.String", "searchable": True, "retrievable": True},
            {"name": "content", "type": "Edm.String", "searchable": True, "retrievable": True},
            {"name": "content_vector", "type": "Collection(Edm.Single)", "searchable": True, "retrievable": False,
             "dimensions": EMBED_DIMS, "vectorSearchProfile": VPROFILE},
            {"name": "file_name", "type": "Edm.String", "filterable": True, "retrievable": True},
            {"name": "file_url", "type": "Edm.String", "filterable": True, "retrievable": True},
            {"name": "page", "type": "Edm.Int32", "filterable": True, "retrievable": True},
        ],
        "vectorSearch": {
            "algorithms": [{"name": "hnsw", "kind": "hnsw"}],
            "vectorizers": [{
                "name": "aoai-vectorizer",
                "kind": "azureOpenAI",
                "azureOpenAIParameters": {"resourceUri": aoai, "deploymentId": EMBED_MODEL, "modelName": EMBED_MODEL},
            }],
            "profiles": [{"name": VPROFILE, "algorithm": "hnsw", "vectorizer": "aoai-vectorizer"}],
        },
        "semantic": {"configurations": [{
            "name": SEM,
            "prioritizedFields": {"titleField": {"fieldName": "title"}, "prioritizedContentFields": [{"fieldName": "content"}]},
        }]},
    }
    skillset = {
        "name": SKILLSET,
        "description": "Page-aware chunking (Document Layout) + embeddings, one index record per chunk.",
        "skills": [
            {
                "@odata.type": "#Microsoft.Skills.Util.DocumentIntelligenceLayoutSkill",
                "name": "layout",
                "context": "/document",
                "outputMode": "oneToMany",
                "outputFormat": "text",
                "extractionOptions": ["locationMetadata"],
                "chunkingProperties": {"unit": "characters", "maximumLength": 2000, "overlapLength": 200},
                "inputs": [{"name": "file_data", "source": "/document/file_data"}],
                "outputs": [{"name": "text_sections", "targetName": "text_sections"}],
            },
            {
                "@odata.type": "#Microsoft.Skills.Text.AzureOpenAIEmbeddingSkill",
                "name": "embed",
                "context": "/document/text_sections/*",
                "resourceUri": aoai,
                "deploymentId": EMBED_MODEL,
                "modelName": EMBED_MODEL,
                "dimensions": EMBED_DIMS,
                "inputs": [{"name": "text", "source": "/document/text_sections/*/content"}],
                "outputs": [{"name": "embedding", "targetName": "content_vector"}],
            },
        ],
        "cognitiveServices": {
            "@odata.type": "#Microsoft.Azure.Search.AIServicesByIdentity",
            "subdomainUrl": account,
            "identity": None,
        },
        "indexProjections": {
            "selectors": [{
                "targetIndexName": INDEX,
                "parentKeyFieldName": "parent_id",
                "sourceContext": "/document/text_sections/*",
                "mappings": [
                    {"name": "content", "source": "/document/text_sections/*/content"},
                    {"name": "content_vector", "source": "/document/text_sections/*/content_vector"},
                    {"name": "page", "source": "/document/text_sections/*/locationMetadata/pageNumber"},
                    {"name": "file_name", "source": "/document/metadata_storage_name"},
                    {"name": "file_url", "source": "/document/metadata_storage_path"},
                    {"name": "title", "source": "/document/metadata_storage_name"},
                ],
            }],
            "parameters": {"projectionMode": "skipIndexingParentDocuments"},
        },
    }
    indexer = {
        "name": INDEXER,
        "dataSourceName": DATASOURCE,
        "targetIndexName": INDEX,
        "skillsetName": SKILLSET,
        "schedule": {"interval": SYNC_INTERVAL},
        "parameters": {
            "batchSize": 1,
            "configuration": {"dataToExtract": "contentAndMetadata", "parsingMode": "default", "allowSkillsetToReadFileData": True},
        },
    }
    return {"datasource": datasource, "index": index, "skillset": skillset, "indexer": indexer}


def sharepoint_definitions(site: str, tenant: str, app_id: str, secret: str, account: str, aoai: str) -> dict:
    """Optional second source: a SharePoint Online library, read by the SharePoint indexer (no Blob copy)."""
    base = definitions("unused", account, aoai)
    index = json.loads(json.dumps(base["index"]))
    index["name"] = SP_INDEX
    index["fields"] = [f for f in index["fields"] if f["name"] != "title"]
    index["semantic"] = {"configurations": [{"name": SEM, "prioritizedFields": {"prioritizedContentFields": [{"fieldName": "content"}]}}]}
    skillset = json.loads(json.dumps(base["skillset"]))
    skillset["name"] = SP_SKILLSET
    sel = skillset["indexProjections"]["selectors"][0]
    sel["targetIndexName"] = SP_INDEX
    sel["mappings"] = [m for m in sel["mappings"] if m["name"] != "title"]
    for m in sel["mappings"]:
        if m["name"] == "file_name":
            m["source"] = "/document/metadata_spo_item_name"
        if m["name"] == "file_url":
            m["source"] = "/document/metadata_spo_item_weburi"
    return {
        "datasource": {
            "name": SP_DATASOURCE,
            "type": "sharepoint",
            "credentials": {"connectionString": f"SharePointOnlineEndpoint={site};ApplicationId={app_id};ApplicationSecret={secret};TenantId={tenant}"},
            "container": {"name": "defaultSiteLibrary", "query": None},
        },
        "index": index,
        "skillset": skillset,
        "indexer": {
            "name": SP_INDEXER,
            "dataSourceName": SP_DATASOURCE,
            "targetIndexName": SP_INDEX,
            "skillsetName": SP_SKILLSET,
            "schedule": {"interval": SYNC_INTERVAL},
            "parameters": {
                "batchSize": 1,
                "configuration": {"indexedFileNameExtensions": ".pdf", "dataToExtract": "contentAndMetadata", "allowSkillsetToReadFileData": True},
            },
        },
    }


def wait_for_indexer(s: "Search", name: str, started: datetime) -> None:
    for _ in range(80):
        st = s.get(f"indexers/{name}/status").json()
        last = st.get("lastResult") or {}
        fresh = last.get("startTime") and datetime.fromisoformat(last["startTime"].replace("Z", "+00:00")) >= started.replace(microsecond=0)
        if fresh and last.get("status") in ("success", "transientFailure", "persistentFailure") and last.get("endTime"):
            print(f"indexer {name}:", last.get("status"), "processed", last.get("itemsProcessed"), "failed", last.get("itemsFailed"))
            if last.get("status") != "success" or last.get("itemsFailed"):
                sys.exit("ERROR: indexing failed: " + str(last.get("errors"))[:1500])
            return
        time.sleep(15)
    sys.exit(f"ERROR: indexer {name} did not finish in time")


def main() -> None:
    cred = DefaultAzureCredential()
    search_ep = f"https://{env('AZURE_AI_SEARCH_SERVICE_NAME')}.search.windows.net"
    storage = env("AZURE_STORAGE_ACCOUNT_NAME")
    storage_id = env("AZURE_STORAGE_ACCOUNT_ID")
    foundry = env("FOUNDRY_PROJECT_ENDPOINT")
    account = foundry.split("/api/projects/")[0]
    aoai = account.replace("services.ai.azure.com", "openai.azure.com")
    deployment = env("AZURE_AI_MODEL_DEPLOYMENT_NAME")

    for p in POLICIES:
        build(p)

    cont = BlobServiceClient(f"https://{storage}.blob.core.windows.net", credential=cred).get_container_client(CONTAINER)
    if not cont.exists():
        cont.create_container()
    for p in POLICIES:
        with open(OUT / p["path"], "rb") as fh:
            cont.upload_blob(p["path"], fh, overwrite=True, metadata={"audience": p["audience"]})
        print("uploaded:", p["path"], "(not ingested)" if not p["path"].startswith(FOLDER + "/") else "")

    s = Search(search_ep, cred)
    # Migrate from a generated blob knowledge source: deleting it also removes its generated objects
    cur = s.get(f"knowledgesources/{KS}")
    if cur.status_code == 200 and cur.json().get("kind") != "searchIndex":
        s.delete(f"knowledgebases/{KB}")
        s.delete(f"knowledgesources/{KS}")
        time.sleep(10)

    d = definitions(storage_id, account, aoai)
    s.call("PUT", f"datasources/{DATASOURCE}", d["datasource"])
    s.call("PUT", f"indexes/{INDEX}", d["index"])
    s.call("PUT", f"skillsets/{SKILLSET}", d["skillset"])
    s.call("PUT", f"indexers/{INDEXER}", d["indexer"])

    sp_site, sp_app = opt_env("SP_SITE_URL"), opt_env("SP_INDEXER_APP_ID")
    sources = [{"name": KS}]
    if sp_site and sp_app:
        sp = sharepoint_definitions(sp_site, env("SP_TENANT_ID"), sp_app, env("SP_INDEXER_APP_SECRET"), account, aoai)
        s.call("PUT", f"datasources/{SP_DATASOURCE}", sp["datasource"])
        s.call("PUT", f"indexes/{SP_INDEX}", sp["index"])
        s.call("PUT", f"skillsets/{SP_SKILLSET}", sp["skillset"])
        s.call("PUT", f"indexers/{SP_INDEXER}", sp["indexer"])
        s.call("PUT", f"knowledgesources/{SP_KS}", {
            "name": SP_KS,
            "kind": "searchIndex",
            "description": "Policy PDFs in a SharePoint Online library, one record per page chunk.",
            "searchIndexParameters": {
                "searchIndexName": SP_INDEX,
                "semanticConfigurationName": SEM,
                "sourceDataFields": [{"name": n} for n in ("file_name", "file_url", "page", "content")],
                "searchFields": [],
            },
        })
        sources.append({"name": SP_KS})
    else:
        print("SharePoint source skipped (SP_SITE_URL / SP_INDEXER_APP_ID not set)")

    s.call("PUT", f"knowledgesources/{KS}", {
        "name": KS,
        "kind": "searchIndex",
        "description": "Approved staff policy PDFs, one record per page chunk.",
        "searchIndexParameters": {
            "searchIndexName": INDEX,
            "semanticConfigurationName": SEM,
            "sourceDataFields": [{"name": n} for n in ("file_name", "file_url", "page", "content")],
            "searchFields": [],
        },
    })
    s.call("PUT", f"knowledgebases/{KB}", {
        "name": KB,
        "description": "Approved staff policy documents (synthetic sample).",
        "knowledgeSources": sources,
        "outputMode": "answerSynthesis",
        "retrievalReasoningEffort": {"kind": "low"},
        "answerInstructions": (
            "Answer only from retrieved content. Support every statement with a [ref_id:N] reference. "
            "For each source used, state its file_url and page exactly as stored."
        ),
        "models": [{
            "kind": "azureOpenAI",
            "azureOpenAIParameters": {"resourceUri": aoai, "deploymentId": deployment, "modelName": deployment},
        }],
    })

    print("Waiting for the first indexer run...")
    started = datetime.now(timezone.utc)
    requests.post(f"{search_ep}/indexers/{INDEXER}/run?api-version={API}", headers=s._h(), timeout=60)
    if len(sources) > 1:
        requests.post(f"{search_ep}/indexers/{SP_INDEXER}/run?api-version={API}", headers=s._h(), timeout=60)
    wait_for_indexer(s, INDEXER, started)
    if len(sources) > 1:
        wait_for_indexer(s, SP_INDEXER, started)

    mcp = f"{search_ep}/knowledgebases/{KB}/mcp?api-version={API}"
    print("KB MCP endpoint:", mcp)
    azd = shutil.which("azd")
    if azd:
        subprocess.run([azd, "env", "set", "KB_MCP_ENDPOINT", mcp], check=True)


if __name__ == "__main__":
    main()
