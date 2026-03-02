#!/usr/bin/env python3
"""
Screenshot → ClickUp MCP Server (HTTP mode for Cloudflare Tunnel + Claude.ai)
"""

import base64
import json
import os
from pathlib import Path

import anthropic
import httpx
import uvicorn
from fastmcp import FastMCP

# ── Config ───────────────────────────────────────────────────────────────────
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "YOUR_ANTHROPIC_API_KEY")
CLICKUP_API_KEY   = os.environ.get("CLICKUP_API_KEY",   "YOUR_CLICKUP_API_KEY")
CLICKUP_LIST_ID   = os.environ.get("CLICKUP_LIST_ID",   "YOUR_CLICKUP_LIST_ID")
PORT              = int(os.environ.get("PORT", 8000))
# ─────────────────────────────────────────────────────────────────────────────

mcp = FastMCP("screenshot-to-clickup")
anthropic_client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)


def analyze_screenshot(image_path: str) -> dict:
    path = Path(image_path)
    if not path.exists():
        raise FileNotFoundError(f"Screenshot not found: {image_path}")

    with open(path, "rb") as f:
        image_data = base64.standard_b64encode(f.read()).decode("utf-8")

    suffix = path.suffix.lower()
    media_type = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                  ".gif": "image/gif", ".webp": "image/webp"}.get(suffix, "image/png")

    response = anthropic_client.messages.create(
        model="claude-opus-4-5",
        max_tokens=1024,
        messages=[{
            "role": "user",
            "content": [
                {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": image_data}},
                {"type": "text", "text": (
                    "Analyze this screenshot and extract a ClickUp ticket. "
                    "Respond ONLY with a JSON object (no markdown, no backticks) with these fields:\n"
                    "- title: short, action-oriented ticket title (max 100 chars)\n"
                    "- description: detailed description of the issue or task shown\n"
                    "- priority: one of 1 (urgent), 2 (high), 3 (normal), 4 (low)\n"
                    "- tags: list of relevant tag strings (max 5)"
                )},
            ],
        }],
    )

    raw = response.content[0].text.strip()
    raw = raw.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    return json.loads(raw)


def create_clickup_ticket(ticket: dict) -> dict:
    url = f"https://api.clickup.com/api/v2/list/{CLICKUP_LIST_ID}/task"
    headers = {"Authorization": CLICKUP_API_KEY, "Content-Type": "application/json"}
    payload = {
        "name": ticket["title"],
        "description": ticket.get("description", ""),
        "priority": ticket.get("priority", 3),
        "tags": ticket.get("tags", []),
    }
    response = httpx.post(url, headers=headers, json=payload, timeout=15)
    response.raise_for_status()
    return response.json()


@mcp.tool()
def screenshot_to_clickup(image_path: str) -> str:
    """
    Takes a screenshot file path, analyzes it with Claude Vision,
    and creates a ClickUp ticket from what it finds.

    Args:
        image_path: Absolute path to the screenshot file (.png, .jpg, .webp)
    """
    try:
        ticket_data = analyze_screenshot(image_path)
        result = create_clickup_ticket(ticket_data)
        return (
            f"✅ ClickUp ticket created!\n\n"
            f"Title: {ticket_data['title']}\n"
            f"Priority: {ticket_data.get('priority', 3)}\n"
            f"Tags: {', '.join(ticket_data.get('tags', []))}\n"
            f"Task ID: {result.get('id', 'N/A')}\n"
            f"URL: {result.get('url', 'N/A')}\n\n"
            f"Description:\n{ticket_data.get('description', '')}"
        )
    except FileNotFoundError as e:
        return f"❌ File not found: {e}"
    except json.JSONDecodeError as e:
        return f"❌ Failed to parse Claude's response as JSON: {e}"
    except httpx.HTTPStatusError as e:
        return f"❌ ClickUp API error: {e.response.status_code} – {e.response.text}"
    except Exception as e:
        return f"❌ Unexpected error: {e}"


if __name__ == "__main__":
    print(f"Starting MCP server on http://localhost:{PORT}")
    print(f"Tunnel with: cloudflared tunnel --url http://localhost:{PORT}")
    # Mount at root path so Claude.ai can find it
    app = mcp.http_app(path="/")
    uvicorn.run(app, host="0.0.0.0", port=PORT)
