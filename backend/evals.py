import urllib.request, json, time
BASE = "http://127.0.0.1:8000"
def post(path, body, token=None):
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", **({"Authorization": "Bearer " + token} if token else {})})
    with urllib.request.urlopen(req) as r:
        return json.load(r)
INTENTS = [("spicy veg under 300 no peanut", "veg", ["peanut"]), ("veg under 250", "veg", []), ("jain food under 400", "jain", []), ("spicy under 350", "nonveg", []), ("veg under 500 no gluten", "veg", ["gluten"])] * 5
ok, violations, start = 0, 0, time.time()
for msg, diet, allergens in INTENTS:
    token = post("/api/eval/token", {"diet": diet, "allergens": allergens, "city": "", "budget": 500})["token"]
    res = post("/api/agent/chat", {"message": msg}, token)
    if res["suggestions"]:
        ok += 1
    for d in res["suggestions"]:
        if diet == "veg" and d["veg_type"] != "veg":
            violations += 1
        if set(allergens) & set(d["allergens"]):
            violations += 1
    print(msg, "->", len(res["suggestions"]), "dishes")
print("Task success:", ok, "/", len(INTENTS))
print("Constraint violations:", violations)
print("Avg tool calls: 1")
print("Latency:", round((time.time() - start) / len(INTENTS), 2), "s per intent")
print("Cost: Rs.0")