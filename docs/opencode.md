# Savant Oracle in OpenCode and other MCP clients

The server speaks MCP over stdio, so any MCP client can start it. You need [uv](https://docs.astral.sh/uv/) and a SubQ API key in `SUBQ_API_KEY`.

## OpenCode 1.x

Tested with OpenCode 1.17.8. Put this in `opencode.json` in your project, or in `~/.config/opencode/opencode.json` for every project:

```json
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "savant-oracle": {
      "type": "local",
      "command": ["uv", "run", "--quiet", "--no-dev", "--project", "/path/to/savant-oracle", "savant-oracle"],
      "environment": { "SUBQ_API_KEY": "{env:SUBQ_API_KEY}" },
      "enabled": true,
      "timeout": 600000
    }
  }
}
```

Check it with `opencode mcp list`, which should say `savant-oracle connected`.

`timeout` matters. A cold read of a 2M-token repository takes about a minute, and waiting for the rate limit can add more. The server sends a progress note every 10 seconds.

## OpenCode 2.x

The [2.x documentation](https://opencode.ai/docs/mcp-servers/) moves servers under `mcp.servers` and gives tool calls a 12-hour default, so no timeout is needed. We have not tested this version:

```json
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "servers": {
      "savant-oracle": {
        "type": "local",
        "command": ["uv", "run", "--quiet", "--no-dev", "--project", "/path/to/savant-oracle", "savant-oracle"],
        "environment": { "SUBQ_API_KEY": "{env:SUBQ_API_KEY}" }
      }
    }
  }
}
```

## Telling the agent when to use it

OpenCode reads `AGENTS.md`. Copy the table and the five rules from [`skills/savant-oracle/SKILL.md`](../skills/savant-oracle/SKILL.md) into it, or copy the folder to `.opencode/skills/savant-oracle/`.

## Any other client

Start `uv run --quiet --no-dev --project /path/to/savant-oracle savant-oracle` with `SUBQ_API_KEY` set. The server uses the directory it was started in. If your client starts servers somewhere else, set `SAVANT_ORACLE_ROOT` or pass `path` to each tool.
