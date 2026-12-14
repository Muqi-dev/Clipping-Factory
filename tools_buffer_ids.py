"""Buffer check: python tools_buffer_ids.py BUFFER_API_KEY
Tumhari organization aur connected channels (TikTok dikhna chahiye) print karta hai."""
import sys, json, requests

key = sys.argv[1]
H = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
q = lambda s: requests.post("https://api.buffer.com", headers=H, json={"query": s}).json()
orgs = q("query { account { organizations { id } } }")
print(json.dumps(orgs, indent=1))
for o in orgs["data"]["account"]["organizations"]:
    ch = q('query { channels(input: { organizationId: "%s" }) { id service type } }' % o["id"])
    print("ORG", o["id"])
    print(json.dumps(ch, indent=1))
