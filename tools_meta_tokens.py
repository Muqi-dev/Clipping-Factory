"""PC par ek baar: python tools_meta_tokens.py APP_ID APP_SECRET SHORT_LIVED_USER_TOKEN
Output: FB_PAGE_ID, META_PAGE_TOKEN (kabhi expire nahi hota), IG_USER_ID."""
import sys, requests

app_id, app_secret, short = sys.argv[1:4]
G = "https://graph.facebook.com/v25.0"
ll = requests.get(f"{G}/oauth/access_token", params={"grant_type": "fb_exchange_token", "client_id": app_id,
                  "client_secret": app_secret, "fb_exchange_token": short}).json()
if "access_token" not in ll:
    sys.exit(f"Long-lived token fail: {ll}")
pages = requests.get(f"{G}/me/accounts", params={"access_token": ll["access_token"]}).json().get("data", [])
if not pages:
    sys.exit("Koi Page nahi mila: token me pages_show_list permission aur Page ka role chahiye.")
for p in pages:
    ig = requests.get(f"{G}/{p['id']}", params={"fields": "instagram_business_account", "access_token": p["access_token"]}).json()
    print("-----")
    print("Page:", p["name"])
    print("FB_PAGE_ID =", p["id"])
    print("META_PAGE_TOKEN =", p["access_token"])
    print("IG_USER_ID =", (ig.get("instagram_business_account") or {}).get("id", "(is Page se koi Instagram linked nahi)"))
