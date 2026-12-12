"""Apne PC par EK baar chalao: python tools_get_youtube_token.py CLIENT_ID CLIENT_SECRET
Browser khulega, Allow karo, terminal me refresh token print hoga."""
import sys, webbrowser, urllib.parse, http.server, requests

cid, secret = sys.argv[1], sys.argv[2]
redirect = "http://localhost:8080"
url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode({
    "client_id": cid, "redirect_uri": redirect, "response_type": "code", "access_type": "offline",
    "prompt": "consent", "scope": "https://www.googleapis.com/auth/youtube.upload"})
code = {}


class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        code["v"] = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("code", [""])[0]
        self.send_response(200); self.end_headers(); self.wfile.write(b"Done, terminal dekho.")

    def log_message(self, *a):
        pass


webbrowser.open(url)
http.server.HTTPServer(("localhost", 8080), H).handle_request()
r = requests.post("https://oauth2.googleapis.com/token", data={
    "code": code["v"], "client_id": cid, "client_secret": secret,
    "redirect_uri": redirect, "grant_type": "authorization_code"})
print(r.json().get("refresh_token") or r.text)
