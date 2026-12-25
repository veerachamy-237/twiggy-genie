# Twiggy Genie

AI food-ordering assistant that finds dishes matching constraints like veg/Jain, budget, spice level, and allergens, with restaurant search, cart, and ordering.

## Run locally

Backend:
cd backend
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000

Frontend:
cd frontend
python -m http.server 5500

Open http://localhost:5500

## Structure
- backend/app - FastAPI API, agent/chat and MCP endpoints
- backend/evals.py - intent evaluation script
- frontend/index.html - static frontend
- data - restaurants, dishes, and intents dataset
