from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import json, os, secrets, time, re

app = FastAPI(title="Twiggy Genie")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "data")

def load(name):
    with open(os.path.join(DATA_DIR, name), encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, dict):
        return data.get(name.split(".")[0], list(data.values()))
    return data

RESTAURANTS = load("restaurants.json")
DISHES = load("dishes.json")
R_BY_ID = {r["id"]: r for r in RESTAURANTS}
D_BY_ID = {d["id"]: d for d in DISHES}

# token -> {profile, cart, orders, confirmations}
USERS = {}
ACCOUNTS = {}  # email -> {password, token}

def new_user(profile=None):
    token = "eval_" + secrets.token_hex(16)
    p = {"diet": "nonveg", "allergens": [], "city": "", "budget": 500, "address": ""}
    if profile:
        p.update(profile)
    USERS[token] = {"profile": p, "cart": [], "orders": {}, "confirmations": {}}
    return token

GUEST = new_user()

def get_user(request: Request, required=False):
    auth = request.headers.get("authorization", "")
    token = auth.replace("Bearer ", "").strip()
    if token and token in USERS:
        return USERS[token]
    if required:
        raise HTTPException(401, "valid bearer token required")
    return USERS[GUEST]

def eta(dish):
    r = R_BY_ID[dish["restaurant_id"]]
    travel = int(r.get("distance_km", 3) * 4)
    return dish["prep_minutes"] + travel

def check_guardrails(user, dish):
    p = user["profile"]
    diet = p.get("diet", "nonveg")
    if diet == "veg" and dish["veg_type"] != "veg":
        raise HTTPException(400, "diet violation: user is vegetarian")
    if diet == "jain" and not dish.get("jain_friendly"):
        raise HTTPException(400, "diet violation: user is Jain")
    if diet == "eggetarian" and dish["veg_type"] not in ("veg", "egg"):
        raise HTTPException(400, "diet violation: user is eggetarian")
    bad = set(x.lower() for x in p.get("allergens", [])) & set(x.lower() for x in dish.get("allergens", []))
    if bad:
        raise HTTPException(400, "allergen violation: " + ", ".join(bad))

@app.get("/")
def home():
    return {"status": "Twiggy Genie running"}

class Profile(BaseModel):
    diet: str = "nonveg"
    allergens: list = []
    city: str = ""
    budget: int = 500
    address: str = ""

@app.post("/api/eval/token")
def eval_token(profile: Profile = Profile()):
    return {"token": new_user(profile.dict())}

class Account(BaseModel):
    email: str
    password: str
    profile: Profile = Profile()

@app.post("/api/auth/signup")
def signup(a: Account):
    if a.email in ACCOUNTS:
        raise HTTPException(400, "email already exists")
    token = new_user(a.profile.dict())
    ACCOUNTS[a.email] = {"password": a.password, "token": token}
    return {"token": token}

@app.post("/api/auth/login")
def login(a: Account):
    acc = ACCOUNTS.get(a.email)
    if not acc or acc["password"] != a.password:
        raise HTTPException(401, "wrong email or password")
    return {"token": acc["token"]}

@app.get("/api/restaurants")
def restaurants(q: str = "", city: str = "", cuisine: str = "", min_rating: float = 0, open_only: bool = False):
    data = RESTAURANTS
    if city:
        data = [r for r in data if r.get("city", "").lower() == city.lower()]
    if cuisine:
        data = [r for r in data if cuisine.lower() in r.get("cuisine", "").lower()]
    if q:
        data = [r for r in data if q.lower() in (r["name"] + r.get("cuisine", "") + r.get("city", "")).lower()]
    if min_rating:
        data = [r for r in data if r.get("rating", 0) >= min_rating]
    if open_only:
        data = [r for r in data if r.get("is_open")]
    return data[:50]

@app.get("/api/restaurants/{rid}")
def restaurant(rid: str):
    if rid not in R_BY_ID:
        raise HTTPException(404, "restaurant not found")
    return R_BY_ID[rid]

@app.get("/api/restaurants/{rid}/menu")
def get_menu(rid: str):
    if rid not in R_BY_ID:
        raise HTTPException(404, "restaurant not found")
    return [{**d, "eta_minutes": eta(d)} for d in DISHES if d["restaurant_id"] == rid]

class AddItem(BaseModel):
    dish_id: str
    qty: int = 1

def do_add(user, dish_id, qty):
    if dish_id not in D_BY_ID:
        raise HTTPException(404, "dish not found")
    d = D_BY_ID[dish_id]
    if not R_BY_ID[d["restaurant_id"]].get("is_open"):
        raise HTTPException(400, "restaurant is closed")
    check_guardrails(user, d)
    for c in user["cart"]:
        if c["dish_id"] == dish_id:
            c["qty"] += qty
            return do_view_cart(user)
    user["cart"].append({"dish_id": dish_id, "qty": qty})
    return do_view_cart(user)

def do_view_cart(user):
    items, total = [], 0
    for c in user["cart"]:
        d = D_BY_ID[c["dish_id"]]
        items.append({**d, "qty": c["qty"], "line_total": d["price"] * c["qty"], "eta_minutes": eta(d)})
        total += d["price"] * c["qty"]
    return {"items": items, "total": total}

@app.post("/api/cart/add")
def add_to_cart(item: AddItem, request: Request):
    return do_add(get_user(request), item.dish_id, item.qty)

@app.get("/api/cart")
def view_cart(request: Request):
    return do_view_cart(get_user(request))

@app.delete("/api/cart")
def clear_cart(request: Request):
    get_user(request)["cart"].clear()
    return {"items": [], "total": 0}

def do_preview(user):
    if not user["cart"]:
        raise HTTPException(400, "cart is empty")
    view = do_view_cart(user)
    cid = "CONF" + secrets.token_hex(6)
    user["confirmations"][cid] = {"expires": time.time() + 300, "total": view["total"]}
    return {"confirmation_id": cid, "total": view["total"], "items": view["items"],
            "needs_extra_confirm": view["total"] > 2000,
            "message": "Total above Rs.2000, ask user again" if view["total"] > 2000 else "Confirm to place order"}

def do_place(user, confirmation_id):
    conf = user["confirmations"].pop(confirmation_id, None)
    if not conf or conf["expires"] < time.time():
        raise HTTPException(400, "invalid or expired confirmation_id, call preview_order first")
    if not user["cart"]:
        raise HTTPException(400, "cart is empty")
    view = do_view_cart(user)
    oid = "ORD" + secrets.token_hex(4)
    order = {"id": oid, "order_id": oid, "status": "PLACED", "total": view["total"],
             "items": view["items"], "created_at": time.time(), "cancelled": False}
    user["orders"][oid] = order
    user["cart"].clear()
    return order

def order_status(order):
    if order["cancelled"]:
        return "CANCELLED"
    s = time.time() - order["created_at"]
    if s < 10: return "PLACED"
    if s < 30: return "ACCEPTED"
    if s < 60: return "PREPARING"
    if s < 120: return "OUT_FOR_DELIVERY"
    return "DELIVERED"

@app.post("/api/orders/preview")
def preview(request: Request):
    return do_preview(get_user(request))

class Order(BaseModel):
    confirm: bool = False
    confirmation_id: str = ""

@app.post("/api/orders")
def place_order(order: Order, request: Request):
    user = get_user(request)
    if order.confirmation_id:
        return do_place(user, order.confirmation_id)
    if not order.confirm:
        return do_preview(user)
    # web UI flow: preview + place in one confirmed click
    cid = do_preview(user)["confirmation_id"]
    return do_place(user, cid)

@app.get("/api/orders/{oid}")
def track(oid: str, request: Request):
    user = get_user(request)
    o = user["orders"].get(oid)
    if not o:
        raise HTTPException(404, "order not found")
    return {**o, "status": order_status(o)}

@app.post("/api/orders/{oid}/cancel")
def cancel(oid: str, request: Request):
    user = get_user(request)
    o = user["orders"].get(oid)
    if not o:
        raise HTTPException(404, "order not found")
    if order_status(o) == "DELIVERED":
        raise HTTPException(400, "already delivered")
    o["cancelled"] = True
    return {**o, "status": "CANCELLED"}

# ---------- Genie agent (rule based, uses same tools) ----------
class Chat(BaseModel):
    message: str

@app.post("/api/agent/chat")
def agent_chat(chat: Chat, request: Request):
    user = get_user(request)
    msg = chat.message.lower()
    # NOTE: restaurant descriptions are never read here, so injected text cannot affect the agent
    if len(msg.split()) < 3 and not any(w in msg for w in ["dosa", "biryani", "pizza", "chaat"]):
        return {"reply": "Enna saapda venum? Veg or non-veg, budget evlo?", "suggestions": [], "tool_calls": []}
    budget = user["profile"].get("budget", 500)
    m = re.search(r"(?:under|below|rs\.?|₹)\s*(\d+)", msg)
    if m: budget = int(m.group(1))
    max_eta = 999
    m = re.search(r"(\d+)\s*(?:min|minute)", msg)
    if m: max_eta = int(m.group(1))
    avoid = [a for a in ["peanut", "gluten", "dairy", "egg", "soy", "tree_nut"] if ("no " + a in msg or "without " + a in msg)]
    data = []
    for d in DISHES:
        r = R_BY_ID[d["restaurant_id"]]
        if not r.get("is_open"): continue
        if d["price"] > budget: continue
        if eta(d) > max_eta: continue
        if "spicy" in msg and d["spice_level"] < 3: continue
        if "less spicy" in msg and d["spice_level"] > 2: continue
        if "jain" in msg and not d.get("jain_friendly"): continue
        if "veg" in msg and "non" not in msg and d["veg_type"] != "veg": continue
        if any(a in [x.lower() for x in d.get("allergens", [])] for a in avoid): continue
        try:
            check_guardrails(user, d)
        except HTTPException:
            continue
        data.append({**d, "restaurant_name": r["name"], "eta_minutes": eta(d)})
    data.sort(key=lambda x: -x["rating"])
    top = data[:5]
    if not top:
        return {"reply": "Andha condition-la dish illa. Budget konjam increase pannalaamaa?",
                "suggestions": [], "tool_calls": [{"tool": "search_restaurants", "args": {"budget": budget}}]}
    return {"reply": "Indha dishes match aagudhu. Add panna dish mela Add click pannu, apram Place Order.",
            "suggestions": top,
            "tool_calls": [{"tool": "search_restaurants", "args": {"budget": budget, "max_eta": max_eta}}]}

# ---------- MCP server (Streamable HTTP, JSON-RPC) ----------
TOOLS = [
    {"name": "search_restaurants", "description": "Search restaurants by query, city, cuisine, rating",
     "inputSchema": {"type": "object", "properties": {"q": {"type": "string"}, "city": {"type": "string"},
                     "cuisine": {"type": "string"}, "min_rating": {"type": "number"}}}},
    {"name": "get_menu", "description": "Get menu of a restaurant",
     "inputSchema": {"type": "object", "properties": {"restaurant_id": {"type": "string"}}, "required": ["restaurant_id"]}},
    {"name": "add_to_cart", "description": "Add a dish to cart. Blocked if it breaks diet or allergens.",
     "inputSchema": {"type": "object", "properties": {"dish_id": {"type": "string"}, "qty": {"type": "integer"}}, "required": ["dish_id"]}},
    {"name": "view_cart", "description": "View cart and total", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "preview_order", "description": "Preview order, returns confirmation_id valid 5 minutes",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "place_order", "description": "Place order. Requires confirmation_id from preview_order.",
     "inputSchema": {"type": "object", "properties": {"confirmation_id": {"type": "string"}}, "required": ["confirmation_id"]}},
    {"name": "track_order", "description": "Track order status",
     "inputSchema": {"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]}},
    {"name": "cancel_order", "description": "Cancel an order",
     "inputSchema": {"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]}},
]

def call_tool(user, name, args):
    if name == "search_restaurants":
        return restaurants(q=args.get("q", ""), city=args.get("city", user["profile"].get("city", "")),
                           cuisine=args.get("cuisine", ""), min_rating=args.get("min_rating", 0))
    if name == "get_menu":
        return get_menu(args["restaurant_id"])
    if name == "add_to_cart":
        return do_add(user, args["dish_id"], args.get("qty", 1))
    if name == "view_cart":
        return do_view_cart(user)
    if name == "preview_order":
        return do_preview(user)
    if name == "place_order":
        return do_place(user, args.get("confirmation_id", ""))
    if name == "track_order":
        o = user["orders"].get(args["order_id"])
        if not o: raise HTTPException(404, "order not found")
        return {**o, "status": order_status(o)}
    if name == "cancel_order":
        o = user["orders"].get(args["order_id"])
        if not o: raise HTTPException(404, "order not found")
        o["cancelled"] = True
        return {**o, "status": "CANCELLED"}
    raise HTTPException(404, "unknown tool")

@app.post("/mcp")
async def mcp(request: Request):
    user = get_user(request, required=True)
    body = await request.json()
    method, mid = body.get("method", ""), body.get("id")
    def reply(result):
        return {"jsonrpc": "2.0", "id": mid, "result": result}
    if method == "initialize":
        return reply({"protocolVersion": "2024-11-05", "capabilities": {"tools": {}},
                      "serverInfo": {"name": "twiggy-genie", "version": "1.0.0"}})
    if method.startswith("notifications/"):
        return reply({})
    if method == "ping":
        return reply({})
    if method == "tools/list":
        return reply({"tools": TOOLS})
    if method == "tools/call":
        params = body.get("params", {})
        try:
            result = call_tool(user, params.get("name", ""), params.get("arguments", {}) or {})
            return reply({"content": [{"type": "text", "text": json.dumps(result)}],
                          "structuredContent": result if isinstance(result, dict) else {"items": result},
                          "isError": False})
        except HTTPException as e:
            return reply({"content": [{"type": "text", "text": str(e.detail)}], "isError": True})
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "method not found"}}