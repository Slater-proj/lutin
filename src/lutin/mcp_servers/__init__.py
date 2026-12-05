"""Local MCP servers Lutin starts for the integration trial (ADR 0034, V2 E-1).

Each file is a whole server, standard library only, started with `python -I <file>`: it imports nothing from Lutin,
so it also runs in another MCP client. `integration_trial` starts them, calls them and records each call.
"""
