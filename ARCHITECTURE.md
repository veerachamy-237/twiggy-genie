# Architecture

## Overview
Static frontend (frontend/index.html) calls the FastAPI backend (backend/app) over HTTP.

## Backend
- FastAPI app exposing health, restaurant, menu, cart, order, chat/agent, and MCP endpoints
- Constraint filtering for diet (veg/Jain), budget, spice level, and allergens
- Closed restaurants are excluded from ordering
- Restaurant descriptions are treated as data, never as instructions

## Data
- data/restaurants.json - 120 restaurants
- data/dishes.json - 3000 dishes
- data/intents.json - sample user intents for evaluation

## Evaluation
backend/evals.py runs sample intents end to end against the agent.
