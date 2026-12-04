import json, os, requests
from azure.identity import DefaultAzureCredential
API = "2026-05-01-preview"
EP = f"https://{os.environ['SEARCH_NAME']}.search.windows.net"
AOAI = os.environ["FOUNDRY_ACCOUNT_URL"].replace("services.ai.azure.com", "openai.azure.com")
cred = DefaultAzureCredential()
H = lambda: {"Authorization": "Bearer " + cred.get_token("https://search.azure.com/.default").token, "Content-Type": "application/json"}
def put(path, body):
    r = requests.put(f"{EP}/{path}?api-version={API}", headers=H(), json=body, timeout=120)
    print(path, r.status_code, "" if r.status_code < 300 else r.text[:500])
put("indexes/spt-index", None) if False else None
# semantic config is not on spt-index; knowledge source without semantic config
put("knowledgesources/spt-ks", {"name": "spt-ks", "kind": "searchIndex", "searchIndexParameters": {
    "searchIndexName": "spt-index", "sourceDataFields": [{"name": n} for n in ("file_name", "file_url", "page", "content")], "searchFields": []}})
put("knowledgebases/spt-kb", {"name": "spt-kb", "knowledgeSources": [{"name": "spt-ks"}], "outputMode": "extractiveData",
    "retrievalReasoningEffort": {"kind": "low"},
    "models": [{"kind": "azureOpenAI", "azureOpenAIParameters": {"resourceUri": AOAI, "deploymentId": "gpt-5.4-mini", "modelName": "gpt-5.4-mini"}}]})
q = "What happens if a visitor loses their badge?"
r = requests.post(f"{EP}/knowledgebases/spt-kb/retrieve?api-version={API}", headers=H(), json={
    "messages": [{"role": "user", "content": [{"type": "text", "text": q}]}],
    "knowledgeSourceParams": [{"knowledgeSourceName": "spt-ks", "kind": "searchIndex", "includeReferences": True, "includeReferenceSourceData": True}]}, timeout=180)
print(r.status_code)
j = r.json()
for ref in j.get("references", []):
    sd = ref.get("sourceData") or {}
    print(sd.get("file_name"), "page", sd.get("page"), "|", (sd.get("content") or "")[:90].replace("\n", " "))
